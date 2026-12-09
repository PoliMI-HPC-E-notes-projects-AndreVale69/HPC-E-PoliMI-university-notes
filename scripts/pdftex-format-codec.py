#!/usr/bin/env python3
"""Compare lossless gzip encodings of a trusted pdfTeX format in isolated replays."""
import argparse
import gzip
import hashlib
import json
import os
from pathlib import Path
import shutil
import statistics
import subprocess as sp
import sys
import time

FORMAT = "hpc-codec-format.fmt"
JOB = "hpc-codec-replay"


def digest(path, compressed=False):
    opener = gzip.open if compressed else open
    with opener(path, "rb") as stream:
        return hashlib.file_digest(stream, "sha256").hexdigest()


def snapshot_digest(root):
    manifest = {}
    for path in sorted(root.rglob("*")):
        if path.is_symlink():
            raise ValueError(f"Unsupported symlink in replay seed: {path}")
        if path.is_file():
            manifest[str(path.relative_to(root))] = digest(path)
        elif not path.is_dir():
            raise ValueError(f"Unsupported replay input: {path}")
    return hashlib.sha256(json.dumps(manifest, sort_keys=True).encode()).hexdigest()


def encode(source, destination, level):
    start = time.monotonic()
    with gzip.open(source, "rb") as raw, destination.open("xb") as encoded:
        with gzip.GzipFile(filename="", fileobj=encoded, mode="wb",
                           compresslevel=level, mtime=0) as writer:
            shutil.copyfileobj(raw, writer, length=1024 * 1024)
    return time.monotonic() - start


def order(items, repetition):
    offset = repetition % len(items)
    sequence = items[offset:] + items[:offset]
    return sequence[::-1] if repetition % 2 else sequence


def run(cmd, directory, env, log, timeout):
    with log.open("wb") as stream:
        start = time.monotonic()
        sp.run(["timeout", "--kill-after=2s", f"{timeout}s", *cmd],
               cwd=directory, env=env, stdout=stream, stderr=sp.STDOUT, check=True)
        return time.monotonic() - start


def replay_digest(directory, env, timeout):
    pdf = directory / (JOB + ".pdf")
    text, raster = directory / "codec-text.txt", directory / "codec-raster.ppm"
    sp.run(["pdftotext", "-layout", str(pdf), str(text)],
           env=env, check=True, timeout=timeout)
    with raster.open("wb") as stream:
        sp.run(["pdftoppm", "-r", "120", str(pdf)], env=env,
               stdout=stream, check=True, timeout=timeout)
    if not raster.stat().st_size:
        raise ValueError("Replay produced no raster output")
    return {"text_sha256": digest(text), "raster_sha256": digest(raster)}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--seed", required=True, type=Path, help="Trusted replay source and dependencies")
    parser.add_argument("--format", required=True, type=Path, help="Original gzip-compressed .fmt")
    parser.add_argument("--document", required=True, help="Main TeX file relative to seed")
    parser.add_argument("--output", required=True, type=Path, help="New directory outside seed/repository")
    parser.add_argument("--levels", type=int, nargs="+", default=[0, 1, 3, 6])
    parser.add_argument("--runs", type=int, default=3)
    parser.add_argument("--timeout", type=int, default=120)
    args = parser.parse_args()
    seed, source, out = args.seed.resolve(), args.format.resolve(), args.output.resolve()
    document = (seed / args.document).resolve()
    root = Path(__file__).resolve().parents[1]
    if not seed.is_dir() or not document.is_file() or not document.is_relative_to(seed):
        parser.error("Use an existing replay source inside the seed")
    if out.exists() or out.is_relative_to(seed) or out.is_relative_to(root):
        parser.error("Use a new output directory outside seed/repository")
    if not source.is_file() or min(args.runs, args.timeout) < 1:
        parser.error("Existing format and positive run count/timeout required")
    if len(set(args.levels)) != len(args.levels) or not all(0 <= n <= 9 for n in args.levels):
        parser.error("Use unique gzip levels in the range 0-9")
    if (seed / FORMAT).exists() or any(seed.glob(JOB + ".*")) or any(seed.glob("codec-*.ppm")) or (seed / "codec-text.txt").exists():
        parser.error("Seed contains reserved replay artifacts")
    seed_sha = snapshot_digest(seed)
    env = dict(os.environ, LC_ALL="C", TZ="UTC", SOURCE_DATE_EPOCH="1767225600", FORCE_SOURCE_DATE="1")
    if env.get("LATEX_TEXLIVE_BIN"):
        env["PATH"] = env["LATEX_TEXLIVE_BIN"] + os.pathsep + env["PATH"]
    for cmd in ("pdftex", "pdftotext", "pdftoppm", "timeout"):
        if not shutil.which(cmd, path=env["PATH"]):
            parser.error(f"Missing required tool: {cmd}")
    out.mkdir(parents=True)
    formats = out / "formats"
    formats.mkdir()
    raw_sha = digest(source, compressed=True)
    report = {"version": 1, "engine": sp.check_output(["pdftex", "--version"], env=env,
                                                     text=True).splitlines()[0],
              "engine_sha256": digest(Path(shutil.which("pdftex", path=env["PATH"]))),
              "document": str(document.relative_to(seed)), "raw_sha256": raw_sha,
              "seed_sha256": seed_sha, "runs_per_variant": args.runs,
              "dpi": 120, "variants": {}, "runs": []}

    def save():
        tmp = out / "report.tmp"
        tmp.write_text(json.dumps(report, indent=2) + "\n")
        tmp.replace(out / "report.json")

    variants = ["original", *[f"gzip-{level}" for level in args.levels]]
    for name in variants:
        path = formats / (name + ".fmt")
        seconds = None
        if name == "original":
            shutil.copyfile(source, path)
        else:
            seconds = encode(source, path, int(name.removeprefix("gzip-")))
        if digest(path, compressed=True) != raw_sha:
            raise ValueError(f"Uncompressed format differs: {name}")
        report["variants"][name] = {"bytes": path.stat().st_size, "offline_encode_seconds": seconds,
                                    "encoded_sha256": digest(path)}
    save()
    expected = None
    for i in range(args.runs):
        for name in order(variants, i):
            trial = out / f"run-{i+1}" / name
            trial.parent.mkdir(exist_ok=True)
            shutil.copytree(seed, trial, symlinks=True)
            if snapshot_digest(trial) != seed_sha:
                raise ValueError("Replay seed changed during snapshot")
            shutil.copyfile(formats / (name + ".fmt"), trial / FORMAT)
            seconds = run(["pdftex", "-fmt=" + FORMAT.removesuffix(".fmt"), "-jobname=" + JOB,
                           "-halt-on-error", "-interaction=nonstopmode", str(document.relative_to(seed))],
                          trial, env, trial / "codec-command.stdout", args.timeout)
            checks = replay_digest(trial, env, args.timeout)
            if expected is None:
                expected = checks
            row = {"variant": name, "run": i+1, "seconds": seconds,
                   "replay": checks, "exact": checks == expected}
            report["runs"].append(row)
            save()
            print(f"{name} run {i+1}: {seconds:.3f}s exact={row['exact']}", flush=True)
            if not row["exact"]:
                raise ValueError(f"Replay differs: {name}")
    for name, variant in report["variants"].items():
        variant["median_seconds"] = statistics.median(
            r["seconds"] for r in report["runs"] if r["variant"] == name)
    report["complete"] = True
    save()
    return 0


if __name__ == "__main__":
    try:
        sys.exit(main())
    except (OSError, ValueError, sp.SubprocessError) as error:
        print(f"format codec: {error}", file=sys.stderr)
        sys.exit(1)
