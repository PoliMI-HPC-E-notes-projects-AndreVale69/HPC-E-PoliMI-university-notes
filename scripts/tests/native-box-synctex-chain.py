#!/usr/bin/env python3
"""Exercise native tag retention over repeated redumps of a two-box format.

A research gate: every figure line and sampled reference inverse position
must match ordinary rendering. Retain reports even on a navigation mismatch.
"""
import argparse
from collections import Counter
import importlib.util
import json
import os
from pathlib import Path
import subprocess as sp
import sys

SCRIPTS = Path(__file__).resolve().parents[1]


def load(name, path):
    spec = importlib.util.spec_from_file_location(name, path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


fixture = load("fixture", SCRIPTS / "tests/native-box-format-smoke.py")
sync = load("sync", SCRIPTS / "synctex-check.py")
fastdump = load("fastdump", SCRIPTS / "latex-fastdump.py")
NAMES = ("hpcBoxA", "hpcBoxB")
CIRCUITS = (
    r"\begin{quantikz}" + "\n" + r"\lstick{$\ket{0}$} & \gate{H} & \qw" + "\n" + r"\end{quantikz}",
    r"\begin{quantikz}" + "\n" + r"\lstick{$\ket{0}$} & \ctrl{1} & \qw \\" + "\n" +
    r"\lstick{$\ket{1}$} & \targ{} & \qw" + "\n" + r"\end{quantikz}",
)


def exercise(root, engine):
    env = fastdump.tex_environment()
    env.update(SOURCE_DATE_EPOCH="1780000000", FORCE_SOURCE_DATE="1", LC_ALL="C", TZ="UTC")
    for key in ("HPC_SYNCTEX_IMPORT", "HPC_SYNCTEX_EXPORT"):
        env.pop(key, None)
    stock, cached = root / "stock", root / "cached"
    stock.mkdir()
    cached.mkdir()
    common = ("-no-mktex=fmt", "-no-shell-escape", "-synctex=-1", "-halt-on-error",
              "-interaction=nonstopmode")

    def run(directory, *cmd, extra=None):
        p = sp.run(cmd, cwd=directory, env={**env, **(extra or {})},
                   stdout=sp.PIPE, stderr=sp.PIPE, timeout=120)
        if p.returncode:
            raise RuntimeError(f"{cmd}: {p.stdout[-2000:]!r} {p.stderr[-2000:]!r}")
        return p.stdout

    def write(directory, name, content):
        (directory / name).write_text(content, encoding="utf-8")

    def source(i):
        return r"\input{circuit" + str(i) + ".tex}"

    def unbox(name):
        return r"\leavevmode\unhcopy" + chr(92) + name + "{}"

    circuits = list(CIRCUITS)
    write(stock, "main.tex", fixture.PREAMBLE + fixture.body([source(0), source(1)]))
    write(cached, "main.tex", fixture.PREAMBLE +
          "".join(fixture.definition(name, source(i), True) for i, name in enumerate(NAMES)) +
          "\\csname endofdump\\endcsname\n" + fixture.body([unbox(n) for n in NAMES]))
    installed = run(cached, "kpsewhich", "mylatexformat.ltx").decode().strip()
    run(cached, sys.executable, str(SCRIPTS / "latex-preamble.py"), "adapter", installed, "loader.ltx")
    loader = cached / "loader.ltx"
    original = loader.read_bytes()
    if original.count(fixture.HOOK) != 1:
        raise ValueError("Unrecognized dump hook")
    loader.write_bytes(original.replace(fixture.HOOK, fixture.STARTUP + fixture.HOOK, 1))
    report = {"version": 1, "engine": str(engine), "steps": []}
    for step, edit in enumerate((None, 0, 1, 0)):
        if edit == 0:
            circuits[0] = circuits[0].replace(r"\gate{H}", r"\gate{X}") if step == 1 else circuits[0].replace(r"\gate{X}", r"\gate{Z}")
        elif edit == 1:
            circuits[1] = circuits[1].replace(r"\ket{1}", r"\ket{0}")
        for directory in (stock, cached):
            for i, text in enumerate(circuits):
                write(directory, f"circuit{i}.tex", text + "%\n")
        tags = cached / f"step-{step}.tags"
        extra = {"HPC_SYNCTEX_EXPORT": str(tags)}
        if not step:
            run(cached, str(engine), "-ini", *common, "-jobname=base",
                "&pdflatex", "loader.ltx", "main.tex", extra=extra)
            fmt = cached / "base.fmt"
        else:
            extra["HPC_SYNCTEX_IMPORT"] = str(cached / f"step-{step-1}.tags")
            # Use a distinct input format filename for the redump, so the
            # old format is never overwritten while it is being loaded.
            parent = cached / f"parent-{step}.fmt"
            fmt.rename(parent)
            write(cached, "update.tex", fixture.definition(NAMES[edit], source(edit)) + "\\dump\n")
            run(cached, str(engine), "-ini", *common, "-jobname="+fixture.UPDATE_JOB,
                "&"+parent.stem, "update.tex", extra=extra)
            fmt = cached / (fixture.UPDATE_JOB + ".fmt")
        run(stock, "pdflatex", *common, "main.tex")
        run(cached, str(engine), *common, "-fmt="+fmt.stem, "main.tex",
            extra={"HPC_SYNCTEX_IMPORT": str(tags)})
        text = [run(d, "pdftotext", "-layout", "main.pdf", "-") for d in (stock, cached)]
        raster = [run(d, "pdftoppm", "-r", "120", "main.pdf") for d in (stock, cached)]
        row = {"step": step, "edited_box": edit, "text_exact": text[0] == text[1],
               "raster_exact": raster[0] == raster[1], "tag_count": len(tags.read_text().splitlines()),
               "forward": [], "reverse": []}
        coordinates = set()
        for i in range(len(NAMES)):
            name = f"circuit{i}.tex"
            for line in sync.source_lines(stock / name, False):
                req = ["view", "-i", f"{line}:1:{name}", "-o", "main.pdf"]
                a,b = [sync.query(d, req, sync.FORWARD) for d in (stock,cached)]
                coordinates.update((v[0],v[1],v[2]) for v in a)
                row["forward"].append({"file": name, "line": line, "exact": a == b,
                                       "stock": len(a), "cached": len(b),
                                       "matching": sum((Counter(a)&Counter(b)).values())})
        for page,x,y in sorted(coordinates):
            req = ["edit", "-o", f"{page}:{x}:{y}:main.pdf"]
            a,b = [sync.query(d, req, sync.REVERSE) for d in (stock,cached)]
            row["reverse"].append({"page": page, "x": x, "y": y, "exact": a == b})
        row["navigation_exact"] = bool(coordinates) and all(x["exact"] for x in row["forward"]+row["reverse"])
        report["steps"].append(row)
        (root / "report.json").write_text(json.dumps(report,indent=2)+"\n")
        print("step",step,"tags",row["tag_count"],"text/raster",row["text_exact"],row["raster_exact"],
              "forward",sum(x["exact"] for x in row["forward"]),"/",len(row["forward"]),
              "reverse",sum(x["exact"] for x in row["reverse"]),"/",len(row["reverse"]),flush=True)
        if not (row["text_exact"] and row["raster_exact"]):
            return 1
    return int(not all(r["navigation_exact"] for r in report["steps"]))


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--engine", type=Path, required=True)
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    root, engine = args.output.resolve(), args.engine.resolve()
    if root.exists() or root.is_relative_to(SCRIPTS.parent):
        parser.error("Use a new diagnostic directory outside the repository")
    if not engine.is_file() or not os.access(engine, os.X_OK):
        parser.error("Expected executable experimental engine")
    root.mkdir(parents=True)
    return exercise(root, engine)


if __name__ == "__main__":
    sys.exit(main())
