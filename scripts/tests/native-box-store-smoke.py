#!/usr/bin/env python3
"""Exercise real INITEX dump/redump publication in a disposable local cache."""
import argparse
import importlib.util
import json
import os
from pathlib import Path
import shutil
import subprocess as sp
import tempfile

SCRIPTS = Path(__file__).resolve().parents[1]


def load(name, path):
    spec = importlib.util.spec_from_file_location(name, path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


store = load("store", SCRIPTS / "pdftex-box-store.py")
fixture = load("fixture", SCRIPTS / "tests/native-box-format-smoke.py")


def exercise(root):
    work = root / "work"
    work.mkdir()
    cache = store.Store(root / "cache")
    env = dict(os.environ, SOURCE_DATE_EPOCH="1780000000", FORCE_SOURCE_DATE="1", LC_ALL="C")
    engine = Path(shutil.which("pdftex")).resolve()

    def run(*cmd):
        result = sp.run(cmd, cwd=work, env=env, stdout=sp.PIPE,
                        stderr=sp.STDOUT, timeout=120)
        if result.returncode:
            raise RuntimeError(f"{cmd}: {result.stdout.decode(errors='replace')[-3000:]}")
        return result.stdout

    def write(name, value):
        (work / name).write_text(value, encoding="utf-8")

    texroot = Path(run("kpsewhich", "-var-value=TEXMFROOT").decode().strip()).resolve()
    installed = run("kpsewhich", "mylatexformat.ltx").decode().strip()
    run("python3", str(SCRIPTS / "latex-preamble.py"), "adapter", installed, "loader.ltx")
    loader = work / "loader.ltx"
    data = loader.read_bytes()
    if data.count(fixture.HOOK) != 1:
        raise ValueError("Unrecognized loader")
    loader.write_bytes(data.replace(fixture.HOOK, fixture.STARTUP + fixture.HOOK, 1))
    write("preamble.tex", fixture.PREAMBLE)
    write("a.tex", fixture.TIKZ + "%\n")
    write("b.tex", fixture.CIRCUIT + "%\n")
    commands = [r"\input{a.tex}", r"\input{b.tex}"]
    write("ordinary.tex", r"\input{preamble.tex}" + "\n" + fixture.body(commands))
    write("cached.tex", r"\input{preamble.tex}" + "\n" +
          "".join(fixture.definition(n, c, True) for n, c in zip(fixture.NAMES, commands)) +
          "\\csname endofdump\\endcsname\n" +
          fixture.body([r"\leavevmode\copy" + "\\" + n + "{}" for n in fixture.NAMES]))
    write("update.tex", fixture.definition(fixture.NAMES[0], commands[0]) + "\\dump\n")
    context = store.sha(store.encode({"engine": store.file_hash(engine),
                                     "loader": store.file_hash(loader),
                                     "source_date": env["SOURCE_DATE_EPOCH"],
                                     "texroot": str(texroot)}))
    manifest = {"version": 1, "context_sha256": context,
                "shared": ["preamble.tex", "ordinary.tex", "cached.tex"],
                "boxes": {"A": {"source": "a.tex", "inputs": [], "depends_on": []},
                          "B": {"source": "b.tex", "inputs": [], "depends_on": []}}}

    def validate_publish(fmt, snapshot, audit, expected, label):
        for name, fmtarg, source in (
            ("stock", "pdflatex", "ordinary.tex"),
            ("replay", fmt.stem, "cached.tex")):
            run(str(engine), "-fmt=" + fmtarg, "-jobname=" + name,
                "-halt-on-error", "-interaction=nonstopmode", "-no-shell-escape", source)
        texts = [run("pdftotext", "-layout", n + ".pdf", "-") for n in ("stock", "replay")]
        rasters = [run("pdftoppm", "-r", "120", n + ".pdf") for n in ("stock", "replay")]
        checkpoints = [(work / (n + ".aux")).read_bytes() for n in ("stock", "replay")]
        pages = [int(line.split(":", 1)[1]) for line in
                 run("pdfinfo", "stock.pdf").decode().splitlines() if line.startswith("Pages:")][0]
        if store.deps.snapshot(work, manifest) != snapshot:
            raise ValueError("Inputs changed during build")
        if texts[0] != texts[1] or rasters[0] != rasters[1] or checkpoints[0] != checkpoints[1]:
            raise ValueError("Replay diverges from ordinary rendering")
        bundle = root / label
        bundle.mkdir()
        state = bundle / "snapshot.json"
        report = bundle / "audit.json"
        receipt = bundle / "validation.json"
        state.write_bytes(store.encode(snapshot))
        report.write_bytes(store.encode(audit))
        receipt.write_bytes(store.encode({
            "version": 1, "format_sha256": store.file_hash(fmt),
            "snapshot_sha256": store.file_hash(state), "audit_sha256": store.file_hash(report),
            "engine_sha256": store.file_hash(engine), "dpi": 120, "pages": pages,
            "raster_exact": True, "text_exact": True, "checkpoints_exact": True}))
        generation = cache.publish(expected, fmt, state, report, receipt, engine)
        for name in ("stock", "replay"):
            shutil.copyfile(work / (name + ".pdf"), bundle / (name + ".pdf"))
        print(label, generation, "pages", pages, "exact text/raster/checkpoints", flush=True)
        return generation

    before = store.deps.snapshot(work, manifest)
    run(str(engine), "-ini", "-recorder", "-no-shell-escape", "-halt-on-error",
        "-interaction=nonstopmode", "-jobname=base", "&pdflatex", "loader.ltx", "cached.tex")
    audit = store.recorder.audit(work, manifest, work / "base.fls", "dump", [],
                                 ["loader.ltx"], [texroot])
    first = validate_publish(work / "base.fmt", before, audit, None, "initial")
    write("a.tex", fixture.TIKZ.replace("{Test}", "{Edited}") + "%\n")
    plan = cache.inspect(work, manifest, engine)
    if plan["action"] != "update" or plan["boxes"] != ["A"]:
        raise ValueError(f"Unexpected update plan: {plan}")
    before = store.deps.snapshot(work, manifest)
    shutil.copyfile(plan["format"], work / "parent.fmt")
    job = fixture.UPDATE_JOB
    run(str(engine), "-ini", "-recorder", "-no-shell-escape", "-halt-on-error",
        "-interaction=nonstopmode", "-jobname=" + job, "&parent", "update.tex")
    update = store.recorder.audit(work, manifest, work / (job + ".fls"), "update", ["A"],
                                  ["parent.fmt", "update.tex"], [texroot])
    update["external"] = store.recorder.merge_external(audit["external"], update["external"])
    store.recorder.verify_external(update["external"])
    # The reserved INITEX update job bypasses startup; use a different format
    # name on replay while retaining the exact generated bytes.
    fmt = work / (job + ".fmt")
    second = validate_publish(fmt, before, update, first, "incremental")
    if cache.current_id() != second or cache.inspect(work, manifest, engine)["action"] != "reuse":
        raise ValueError("Unexpected final cache state")
    cache.read(first)
    print("PASS: preserved parent, validated incremental generation, unchanged input reuse", flush=True)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", type=Path)
    args = parser.parse_args()
    if args.output:
        root = args.output.resolve()
        if root.exists() or root.is_relative_to(SCRIPTS.parent):
            parser.error("Use a new output directory outside the repository")
        root.mkdir(parents=True)
        exercise(root)
    else:
        with tempfile.TemporaryDirectory(prefix="native-box-store-") as tmp:
            exercise(Path(tmp))


if __name__ == "__main__":
    main()
