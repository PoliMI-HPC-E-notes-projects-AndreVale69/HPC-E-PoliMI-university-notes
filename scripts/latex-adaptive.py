#!/usr/bin/env python3
"""Select a preamble policy using an explicitly supplied local benchmark report."""
import contextlib
import hashlib
import importlib.util
import io
import json
import os
from pathlib import Path
import platform
import shutil
import subprocess as sp
import sys
import tempfile

SCRIPTS = Path(__file__).resolve().parent


def load(name):
    spec = importlib.util.spec_from_file_location(name, SCRIPTS / (name + ".py"))
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def sha(path):
    with path.open("rb") as stream:
        return hashlib.file_digest(stream, "sha256").hexdigest()


def tools_key():
    return {p.name: sha(p) for p in sorted([*SCRIPTS.glob("latex-*"), SCRIPTS / "pdftex-isolated-workers.py", SCRIPTS / "latex-shims" / "pdflatex"]) if p.is_file()}


def environment_key():
    """Fingerprint this host and the selected local TeX installation."""
    data = {"host": platform.node(), "system": platform.system(),
            "machine": platform.machine(), "cpus": os.cpu_count(),
            "env": {k: os.environ.get(k, "") for k in (
                "PATH", "TEXINPUTS", "TEXMFCNF", "TEXMFROOT", "TEXMFDIST",
                "TEXMFHOME", "TEXMFLOCAL", "TEXMFVAR", "TEXMFCONFIG",
                "TEXMFSYSVAR", "TEXMFSYSCONFIG", "SOURCE_DATE_EPOCH",
                "FORCE_SOURCE_DATE", "LANG", "LC_ALL", "TZ")}}
    for command in ("pdftex", "pdflatex", "latexmk", "kpsewhich"):
        path = shutil.which(command)
        if not path:
            raise ValueError(f"Missing tool: {command}")
        data[command] = [str(Path(path).resolve()), sha(Path(path))]
    for name, args in (
        ("loader", ["mylatexformat.ltx"]),
        ("base", ["-engine=pdftex", "-format=fmt", "pdflatex.fmt"]),
    ):
        path = Path(sp.check_output(["kpsewhich", *args], text=True).strip())
        data[name] = [str(path), sha(path)]
    root = Path(sp.check_output(["kpsewhich", "-var-value=TEXMFROOT"], text=True).strip())
    db = root / "tlpkg/texlive.tlpdb"
    if db.is_file():
        st = db.stat()
        data["package_database"] = [str(db), st.st_size, st.st_mtime_ns, st.st_ctime_ns]
    return hashlib.sha256(json.dumps(data, sort_keys=True).encode()).hexdigest()


def preamble_key(source):
    result = load("latex-preamble").boundary(source.read_text(encoding="utf-8"), "auto")
    if result is None:
        raise ValueError("Unsupported preamble")
    kind, prefix = result
    return {"kind": kind, "sha256": hashlib.sha256(prefix.encode()).hexdigest()}


def fingerprint(manifest):
    # The dependency helper uses relative paths against the current document
    # directory. Reuse its exact semantics instead of duplicating them.
    with contextlib.redirect_stdout(io.StringIO()) as out:
        load("latex-fmt-deps").fingerprint(str(manifest))
    return out.getvalue().strip()


def capture(source, manifest):
    return {"preamble": preamble_key(source),
            "inputs": json.loads(manifest.read_text()),
            "dependency_key": fingerprint(manifest)}


def choose(source, report_path):
    """Fail closed to the ordinary renderer; never trust a stale profile."""
    if not report_path or not report_path.is_file():
        return "off", "No local benchmark report"
    try:
        if report_path.stat().st_size > 16 * 1024 * 1024:
            raise ValueError("Report too large")
        report = json.loads(report_path.read_text())
        if report.get("version") != 2:
            raise ValueError("Unsupported benchmark report version")
        root = Path(sp.check_output(["git", "rev-parse", "--show-toplevel"],
                                    cwd=source.parent, text=True,
                                    stderr=sp.DEVNULL).strip()).resolve()
        name = source.resolve().relative_to(root).as_posix()
        rows = [r for r in report["documents"] if r["document"] == name]
        if len(rows) != 1:
            return "off", "No unique calibration for this document"
        row = rows[0]
        recommendation = load("latex-benchmark").recommend(row)
        if recommendation["policy"] != "cached":
            return "off", recommendation["reason"]
        if report["dpi"] < 120:
            raise ValueError("Calibration must compare at least 120 DPI")
        if report["tool_sha256"] != tools_key() or report["environment_key"] != environment_key():
            raise ValueError("Toolchain, scripts or environment changed")
        calibration = row["calibration"]
        if calibration["preamble"] != preamble_key(source):
            raise ValueError("Preamble changed since calibration")
        # A report is data, never executable configuration. The temporary
        # manifest is outside the source tree and is removed after checking.
        with tempfile.TemporaryDirectory(prefix="latex-calibration-") as tmp:
            manifest = Path(tmp) / "inputs.json"
            manifest.write_text(json.dumps(calibration["inputs"]))
            if fingerprint(manifest) != calibration["dependency_key"]:
                raise ValueError("Recorded format dependencies changed")
        return "auto", "Validated local performance calibration"
    except (OSError, ValueError, KeyError, TypeError, IndexError, sp.SubprocessError) as error:
        return "off", str(error)


def main():
    if len(sys.argv) == 2 and sys.argv[1] == "environment":
        print(environment_key())
        return
    if len(sys.argv) == 4 and sys.argv[1] == "capture":
        print(json.dumps(capture(Path(sys.argv[2]), Path(sys.argv[3]))))
        return
    if len(sys.argv) == 4 and sys.argv[1] == "choose":
        source = Path(sys.argv[2]).resolve()
        report = Path(sys.argv[3]).resolve() if sys.argv[3] else None
        os.chdir(source.parent)
        policy, reason = choose(source, report)
        print(f"LaTeX adaptive: {policy} ({reason})", file=sys.stderr)
        print(policy)
        return
    raise SystemExit("usage: latex-adaptive.py environment | capture main.tex manifest.json | choose main.tex report.json")


if __name__ == "__main__":
    main()
