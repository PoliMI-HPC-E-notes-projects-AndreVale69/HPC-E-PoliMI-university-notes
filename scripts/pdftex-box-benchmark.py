#!/usr/bin/env python3
"""Measure explicit native TikZ/Quantikz box redumps on controlled fixtures.

This is research tooling, not an automatic body-to-preamble transformation.
Every update is compared with ordinary rendering and a complete format rebuild.
"""
import argparse
import gzip
import hashlib
import importlib.util
import json
import os
from pathlib import Path
import shutil
import subprocess as sp
import sys
import time

SCRIPTS = Path(__file__).resolve().parent


def load(name, path):
    spec = importlib.util.spec_from_file_location(name, path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


fixture = load("box_fixture", SCRIPTS / "tests/native-box-format-smoke.py")
benchmark = load("benchmark", SCRIPTS / "latex-benchmark.py")
fastdump = load("fastdump", SCRIPTS / "latex-fastdump.py")


def box_name(index):
    """Stable TeX control sequence containing only letters."""
    if index < 0:
        raise ValueError("Negative box index")
    result = ""
    while True:
        index, rem = divmod(index, 26)
        result = chr(65 + rem) + result
        if not index:
            return "hpcBox" + result
        index -= 1


def box_code(index, revision):
    if index % 2:
        gate = ("H", "X", "Z", "Y")[revision % 4]
        return fixture.CIRCUIT.replace(r"\gate{H}", r"\gate{" + gate + "}")
    return fixture.TIKZ.replace("{Test}", "{Box " + str(index+1) + " v" + str(revision) + "}")


def edit_indices(count, changed, offset):
    if not 1 <= changed <= count:
        raise ValueError("Edited box count must be between one and total boxes")
    return [(offset+i) % count for i in range(changed)]


def full_source(revisions):
    names = [box_name(i) for i in range(len(revisions))]
    definitions = "".join(fixture.definition(name, box_code(i, revisions[i]), True)
                          for i, name in enumerate(names))
    return (fixture.PREAMBLE + definitions + "\\csname endofdump\\endcsname\n"
            + fixture.body([r"\leavevmode\copy" + "\\" + name + "{}" for name in names]))


def update_source(revisions, changed):
    return "".join(fixture.definition(box_name(i), box_code(i, revisions[i]))
                   for i in changed) + "\\dump\n"


def raw_hash(path):
    with gzip.open(path, "rb") as stream:
        return hashlib.file_digest(stream, "sha256").hexdigest()


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--boxes", type=int, default=12)
    parser.add_argument("--edits", type=int, nargs="+", default=[1, 4, 12])
    parser.add_argument("--fastdump", type=Path, help="Optional compatible INITEX engine")
    parser.add_argument("--timeout", type=int, default=120)
    args = parser.parse_args()
    out = args.output.resolve()
    if out.exists() or out.is_relative_to(SCRIPTS.parent):
        parser.error("Use a new output directory outside the repository")
    if not 1 <= args.boxes <= 128 or any(not 1 <= n <= args.boxes for n in args.edits) or args.timeout < 1:
        parser.error("Use 1-128 boxes, valid edit sizes and a positive timeout")
    env = fastdump.tex_environment()
    env.update(LC_ALL="C", TZ="UTC", SOURCE_DATE_EPOCH="1780000000", FORCE_SOURCE_DATE="1")
    if args.fastdump:
        fastdump.validate(args.fastdump.resolve())
    out.mkdir(parents=True)
    work = out / "work"
    work.mkdir()
    report = {"version": 1, "kind": "explicit-native-box-fixture",
              "boxes": args.boxes, "edit_sizes": args.edits, "dpi": 120,
              "engine": sp.check_output(["pdftex", "--version"], env=env, text=True).splitlines()[0],
              "stock_engine_sha256": benchmark.sha(Path(shutil.which("pdftex")).resolve()),
              "tool_sha256": {str(p.relative_to(SCRIPTS)): benchmark.sha(p) for p in (
                  Path(__file__).resolve(), SCRIPTS / "tests/native-box-format-smoke.py",
                  SCRIPTS / "latex-preamble.py", SCRIPTS / "latex-benchmark.py",
                  SCRIPTS / "latex-fastdump.py")},
              "fastdump_sha256": benchmark.sha(args.fastdump.resolve()) if args.fastdump else None,
              "steps": []}

    def save():
        tmp = out / "report.tmp"
        tmp.write_text(json.dumps(report, indent=2) + "\n")
        tmp.replace(out / "report.json")

    def run(label, *cmd):
        with (out / (label + ".log")).open("wb") as stream:
            start = time.monotonic()
            sp.run(["timeout", "--kill-after=2s", f"{args.timeout}s", *cmd],
                   cwd=work, env=env, stdout=stream, stderr=sp.STDOUT, check=True)
            return time.monotonic() - start

    def write(name, text):
        (work / name).write_text(text, encoding="utf-8")

    def render(label, source, fmt=None):
        cmd = ["pdflatex", "-halt-on-error", "-interaction=nonstopmode", "-jobname=" + label]
        if fmt:
            cmd.append("-fmt=" + fmt)
        return run(label, *cmd, source)

    def equivalent(reference, candidate):
        def checks(name):
            pdf = work / (name + ".pdf")
            text = sp.check_output(["pdftotext", "-layout", str(pdf), "-"], env=env,
                                   timeout=args.timeout)
            return (hashlib.sha256(text).hexdigest(),
                    benchmark.raster_hashes(pdf, 120, out / (name + "-raster.log")))
        a, b = checks(reference), checks(candidate)
        return {"text_exact": a[0] == b[0], "raster_exact": a[1] == b[1], "pages": len(a[1])}

    installed = sp.check_output(["kpsewhich", "mylatexformat.ltx"], env=env, text=True).strip()
    run("loader", sys.executable, str(SCRIPTS / "latex-preamble.py"), "adapter", installed, "loader.ltx")
    loader = work / "loader.ltx"
    data = loader.read_bytes()
    if data.count(fixture.HOOK) != 1:
        raise ValueError("Unrecognized format dump hook")
    loader.write_bytes(data.replace(fixture.HOOK, fixture.STARTUP + fixture.HOOK, 1))
    revisions = [0] * args.boxes
    # Keep one stable job name for full builds and the reserved job for redumps.
    init = ["-ini", "-halt-on-error", "-interaction=nonstopmode"]
    previous = None
    save()
    for step, changed_count in enumerate([0, *args.edits]):
        changed = edit_indices(args.boxes, changed_count, step-1) if step else []
        for i in changed:
            revisions[i] += 1
        prefix = f"step-{step}"
        row = {"step": step, "changed": changed, "revisions": list(revisions)}
        report["steps"].append(row)
        write("ordinary.tex", fixture.PREAMBLE + fixture.body(
            [box_code(i, r) for i, r in enumerate(revisions)]))
        write("cached.tex", full_source(revisions))
        row["ordinary_seconds"] = render(prefix+"-ordinary", "ordinary.tex")
        row["full_dump_seconds"] = run(prefix+"-full-dump", "pdftex", *init,
                                      "-jobname=full", "&pdflatex", "loader.ltx", "cached.tex")
        row["full_format_bytes"] = (work / "full.fmt").stat().st_size
        row["full_format_raw_sha256"] = raw_hash(work / "full.fmt")
        row["full_replay_seconds"] = render(prefix+"-full-replay", "cached.tex", "full")
        row["full_equivalence"] = equivalent(prefix+"-ordinary", prefix+"-full-replay")
        if not all(row["full_equivalence"][k] for k in ("text_exact", "raster_exact")):
            save()
            raise ValueError(f"Full replay differs at step {step}")
        if previous is None:
            shutil.copyfile(work / "full.fmt", work / "chain.fmt")
        else:
            write("update.tex", update_source(revisions, changed))
            update = [*init, "-jobname=" + fixture.UPDATE_JOB, "&chain", "update.tex"]
            generated = work / (fixture.UPDATE_JOB + ".fmt")
            row["stock_update_seconds"] = run(prefix+"-stock-update", "pdftex", *update)
            stock_raw = raw_hash(generated)
            row["stock_update_raw_sha256"] = stock_raw
            shutil.copyfile(generated, work / "next.fmt")
            if args.fastdump:
                row["fastdump_update_seconds"] = run(prefix+"-fastdump-update",
                    str(args.fastdump.resolve()), *update)
                row["fastdump_update_raw_sha256"] = raw_hash(generated)
                row["raw_exact"] = row["fastdump_update_raw_sha256"] == stock_raw
                if not row["raw_exact"]:
                    save()
                    raise ValueError(f"FastDump format differs at step {step}")
                shutil.copyfile(generated, work / "next.fmt")
            row["updated_format_bytes"] = (work / "next.fmt").stat().st_size
            row["updated_format_raw_sha256"] = raw_hash(work / "next.fmt")
            row["incremental_replay_seconds"] = render(prefix+"-incremental", "cached.tex", "next")
            row["incremental_equivalence"] = equivalent(prefix+"-ordinary", prefix+"-incremental")
            if not all(row["incremental_equivalence"][k] for k in ("text_exact", "raster_exact")):
                save()
                raise ValueError(f"Incremental replay differs at step {step}")
            shutil.copyfile(work / "next.fmt", work / "chain.fmt")
        row["full_seconds"] = row["full_dump_seconds"] + row["full_replay_seconds"]
        if previous is not None:
            row["incremental_seconds"] = (row.get("fastdump_update_seconds", row["stock_update_seconds"])
                                          + row["incremental_replay_seconds"])
        previous = step
        save()
        print(prefix, "changed", changed_count, "full dump", round(row["full_dump_seconds"],3),
              "update", round(row.get("fastdump_update_seconds", row.get("stock_update_seconds",0)),3),
              "equivalent", True, flush=True)
    report["complete"] = True
    save()
    return 0


if __name__ == "__main__":
    try:
        sys.exit(main())
    except (OSError, ValueError, RuntimeError, sp.SubprocessError) as error:
        print(f"Native box benchmark: {error}", file=sys.stderr)
        sys.exit(1)
