#!/usr/bin/env python3
"""Compare INITEX dumps and stock-engine replay for a fragmented free list.

Run on a trusted local TeX installation. The tested engines must come from
the same pdfTeX release; no installed format is modified.
"""
import argparse
import gzip
import hashlib
import importlib.util
import json
import os
from pathlib import Path
import shutil
import statistics
import subprocess as sp
import sys
import time


def digest(path, compressed=False):
    opener = gzip.open if compressed else open
    with opener(path, "rb") as stream:
        return hashlib.file_digest(stream, "sha256").hexdigest()


def tex_environment():
    path = Path(__file__).with_name("latex-fastdump.py")
    spec = importlib.util.spec_from_file_location("fastdump", path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    env = module.tex_environment()
    env.update(SOURCE_DATE_EPOCH="1767225600", FORCE_SOURCE_DATE="1", TZ="UTC")
    return env


def run(cmd, cwd, env, log):
    start = time.monotonic()
    with log.open("wb") as stream:
        rc = sp.run(cmd, cwd=cwd, env=env, stdout=stream, stderr=sp.STDOUT).returncode
    if rc:
        raise RuntimeError(f"Command failed: {log}")
    return round(time.monotonic() - start, 3)


def fixture(n):
    # Allocate variable-size rule/kern/box nodes, then free alternate boxes.
    # Retain the rest across the dump to make the free list fragmented.
    return r"""\newbox\HPCempty
\newcount\HPCi
\HPCi=0
\loop
  \expandafter\newbox\csname HPCbox\the\HPCi\endcsname
  \global\expandafter\setbox\csname HPCbox\the\HPCi\endcsname=\hbox{%
    \vrule width1pt height2pt depth1pt\kern1pt
    \vrule width2pt height3pt depth1pt\kern2pt
    \hbox{\vrule width3pt height4pt depth1pt}%
    \kern3pt\vrule width4pt height5pt depth1pt}
  \advance\HPCi by1
\ifnum\HPCi<""" + str(n) + r"""\repeat
\HPCi=0
\loop
  \global\expandafter\setbox\csname HPCbox\the\HPCi\endcsname=\box\HPCempty
  \advance\HPCi by2
\ifnum\HPCi<""" + str(n) + r"""\repeat
\dump
"""


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--original", required=True, type=Path)
    parser.add_argument("--fastdump", required=True, type=Path)
    parser.add_argument("--output", required=True, type=Path)
    parser.add_argument("--boxes", type=int, default=8192)
    parser.add_argument("--runs", type=int, default=3)
    args = parser.parse_args()
    if not 2 <= args.boxes <= 16000 or args.boxes % 2 or args.runs < 1:
        parser.error("Use an even box count from 2 to 16000 and at least one run")
    engines = {"original": args.original.resolve(), "fastdump": args.fastdump.resolve()}
    env = tex_environment()
    versions = {k: sp.check_output([str(v), "--version"], env=env, text=True).splitlines()[0]
                for k, v in engines.items()}
    if versions["original"] != versions["fastdump"]:
        parser.error(f"Engine versions differ: {versions}")
    out = args.output.resolve()
    out.mkdir(parents=True, exist_ok=False)
    (out / "fragmented.tex").write_text("\\makeatletter\n" + fixture(args.boxes))
    (out / "replay.tex").write_text(r"""\documentclass{article}
\begin{document}
Format replay:
\expandafter\ifvoid\csname HPCbox0\endcsname empty\else ERROR\fi;
\expandafter\copy\csname HPCbox1\endcsname;
\expandafter\copy\csname HPCbox""" + str(args.boxes - 1) + r"""\endcsname.
\end{document}
""")
    report = {"versions": versions, "boxes": args.boxes, "runs": [],
              "engine_sha256": {k: digest(v) for k, v in engines.items()}}
    for i in range(args.runs):
        pair = {}
        for mode in (("original", "fastdump") if i % 2 == 0 else ("fastdump", "original")):
            fmt = out / "fragmented.fmt"
            fmt.unlink(missing_ok=True)
            seconds = run([str(engines[mode]), "-ini", "-halt-on-error",
                           "-interaction=nonstopmode", "-jobname=fragmented",
                           "&pdflatex", "fragmented.tex"], out, env,
                          out / f"{i}-{mode}-dump.log")
            raw = digest(fmt, compressed=True)
            shutil.copy2(fmt, out / f"{mode}.fmt")
            pair[mode] = {"seconds": seconds, "raw_sha256": raw}
            print(f"{mode}: {seconds:.3f}s raw SHA-256 {raw}", flush=True)
        pair["raw_exact"] = pair["original"]["raw_sha256"] == pair["fastdump"]["raw_sha256"]
        report["runs"].append(pair)
        (out / "report.json").write_text(json.dumps(report, indent=2) + "\n")
        if not pair["raw_exact"]:
            raise RuntimeError("Decompressed format bytes differ")
    # Use the installed ordinary engine, not the experimental engine, to
    # consume each format. Compare the page raster and text.
    for mode in engines:
        run(["pdflatex", "-fmt=" + mode, "-jobname=replay-" + mode,
             "-halt-on-error", "-interaction=nonstopmode", "replay.tex"],
            out, env, out / f"{mode}-replay.log")
        sp.run(["pdftotext", "-layout", str(out / f"replay-{mode}.pdf"),
                str(out / f"{mode}.txt")], check=True)
        with (out / f"{mode}.ppm").open("wb") as raster:
            sp.run(["pdftoppm", "-r", "120", str(out / f"replay-{mode}.pdf")],
                   stdout=raster, check=True)
    report["text_exact"] = digest(out / "original.txt") == digest(out / "fastdump.txt")
    report["raster_exact"] = digest(out / "original.ppm") == digest(out / "fastdump.ppm")
    report["median_seconds"] = {m: statistics.median(r[m]["seconds"] for r in report["runs"])
                                for m in engines}
    (out / "report.json").write_text(json.dumps(report, indent=2) + "\n")
    print(json.dumps(report, indent=2))
    return int(not report["text_exact"] or not report["raster_exact"])


if __name__ == "__main__":
    sys.exit(main())
