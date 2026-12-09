#!/usr/bin/env python3
"""Profile trusted pdfTeX workloads in isolated copies using Linux perf."""
import argparse
import hashlib
import json
import os
import platform
from pathlib import Path
import shutil
import signal
import statistics
import subprocess as sp
import sys
import time

GROUPS = (
    ("cycles:u", "instructions:u"),
    ("branches:u", "branch-misses:u"),
    ("cache-references:u", "cache-misses:u"),
)


def parse_stat(raw, events, min_running=95.0):
    """Parse perf's delimited output; reject unavailable or multiplexed counts."""
    counters = {}
    for line in raw.splitlines():
        columns = line.split(";")
        if len(columns) < 5 or columns[2] not in events:
            continue
        value, _, event, _, running = columns[:5]
        if event in counters:
            raise ValueError(f"Duplicate perf event: {event}")
        try:
            count, percent = int(value), float(running)
        except ValueError as exc:
            raise ValueError(f"Unavailable perf event: {event}: {value}") from exc
        if count < 0 or not min_running <= percent <= 100:
            raise ValueError(f"Insufficient running time for {event}: {percent}%")
        counters[event] = {"count": count, "running_percent": percent}
    if set(counters) != set(events):
        raise ValueError(f"Missing perf events: {set(events) - set(counters)}")
    return counters


def ratio(counters, numerator, denominator):
    den = counters[denominator]["count"]
    return counters[numerator]["count"] / den if den else None


def run(cmd, cwd, env, log, timeout):
    start = time.monotonic()
    with log.open("wb") as stream:
        # GNU timeout enforces the deadline without Python's timed-wait
        # polling interval biasing short wall-clock measurements.
        process = sp.Popen(["timeout", "--kill-after=2s", f"{timeout}s", *cmd],
                           cwd=cwd, env=env, stdout=stream, stderr=sp.STDOUT,
                           start_new_session=True)
        try:
            rc = process.wait()
        except KeyboardInterrupt:
            try:
                os.killpg(process.pid, signal.SIGTERM)
                process.wait(timeout=2)
            except sp.TimeoutExpired:
                os.killpg(process.pid, signal.SIGKILL)
                process.wait()
            except ProcessLookupError:
                pass
            raise
    if rc:
        raise RuntimeError(f"Command exited {rc}; see {log}")
    return time.monotonic() - start


def digest(path):
    with path.open("rb") as stream:
        return hashlib.file_digest(stream, "sha256").hexdigest()


def snapshot_digest(directory):
    manifest = {}
    for path in sorted(directory.rglob("*")):
        if path.is_symlink():
            raise ValueError(f"Unsupported symlink in profiling seed: {path}")
        if path.is_file():
            manifest[str(path.relative_to(directory))] = digest(path)
        elif not path.is_dir():
            raise ValueError(f"Unsupported profiling seed input: {path}")
    return hashlib.sha256(json.dumps(manifest, sort_keys=True).encode()).hexdigest()


def engine_arg(value):
    name, sep, path = value.partition("=")
    if not sep or not name or not all(c.isascii() and (c.isalnum() or c in "_-") for c in name):
        raise argparse.ArgumentTypeError("Use NAME=/absolute/path/to/pdftex")
    binary = Path(path).expanduser().resolve()
    if not binary.is_file() or not os.access(binary, os.X_OK):
        raise argparse.ArgumentTypeError(f"Not an executable: {binary}")
    return name, binary


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--seed", type=Path, required=True, help="Trusted source/auxiliary snapshot")
    parser.add_argument("--output", type=Path, required=True, help="New directory outside seed and repository")
    parser.add_argument("--engine", type=engine_arg, action="append", required=True)
    parser.add_argument("--runs", type=int, default=3, help="Repetitions per counter group")
    parser.add_argument("--cpu", type=int, help="Optional logical CPU affinity")
    parser.add_argument("--frequency", type=int, default=499, help="Sampling frequency in Hz")
    parser.add_argument("--timeout", type=int, default=600, help="Seconds per invocation")
    parser.add_argument("command", nargs=argparse.REMAINDER, help="Identical pdfTeX arguments after --")
    args = parser.parse_args()
    command = args.command[1:] if args.command[:1] == ["--"] else args.command
    seed, out = args.seed.resolve(), args.output.resolve()
    root = Path(__file__).resolve().parents[1]
    if not seed.is_dir() or out.exists() or out.is_relative_to(seed) or out.is_relative_to(root):
        parser.error("Use an existing seed and a new output directory outside seed/repository")
    if min(args.runs, args.timeout, args.frequency) < 1 or not command:
        parser.error("Positive repetition/frequency/timeout and pdfTeX arguments required")
    engines = dict(args.engine)
    if len(engines) != len(args.engine):
        parser.error("Engine names must be unique")
    if args.cpu is not None and args.cpu not in os.sched_getaffinity(0):
        parser.error("Requested CPU not available")
    if not all(shutil.which(cmd) for cmd in ("perf", "timeout")) or (args.cpu is not None and not shutil.which("taskset")):
        parser.error("Linux perf, GNU timeout and optionally taskset are required")
    env = dict(os.environ, LC_ALL="C", TZ="UTC", SOURCE_DATE_EPOCH="1767225600", FORCE_SOURCE_DATE="1")
    if env.get("LATEX_TEXLIVE_BIN"):
        env["PATH"] = env["LATEX_TEXLIVE_BIN"] + os.pathsep + env["PATH"]
    # Reuse the installed distribution's package/configuration tree even for
    # source-built binaries outside its executable directory.
    for key in ("TEXMFCNF", "TEXMFROOT"):
        value = sp.check_output(["kpsewhich", "-var-value=" + key], env=env, text=True).strip()
        if value:
            env[key] = value
    versions = {name: sp.check_output([str(binary), "--version"], env=env, text=True).splitlines()[0]
                for name, binary in engines.items()}
    if len(set(versions.values())) != 1:
        parser.error(f"Engine versions differ: {versions}")
    seed_sha = snapshot_digest(seed)
    out.mkdir(parents=True)
    affinity = ["taskset", "-c", str(args.cpu)] if args.cpu is not None else []
    report = {"version": 1, "seed": str(seed), "seed_sha256": seed_sha,
              "args": command, "cpu": args.cpu, "frequency": args.frequency,
              "platform": platform.platform(),
              "processor": platform.processor(),
              "script_sha256": digest(Path(__file__)),
              "perf_version": sp.check_output(["perf", "--version"], text=True).strip(),
              "engines": {name: {"path": str(binary), "sha256": digest(binary), "version": versions[name]}
                          for name, binary in engines.items()}, "runs": [], "samples": {}}

    def save():
        tmp = out / "report.tmp"
        tmp.write_text(json.dumps(report, indent=2) + "\n")
        tmp.replace(out / "report.json")

    # A fresh copy per invocation keeps generated outputs or changing aux
    # files from influencing subsequent trials. Copy time is not measured.
    def trial(name, label):
        directory = out / label / name
        directory.mkdir(parents=True)
        work = directory / "work"
        shutil.copytree(seed, work, symlinks=True)
        if snapshot_digest(work) != seed_sha:
            raise ValueError("Profiling seed changed during snapshot")
        return directory, work, [str(engines[name]), *command]

    save()
    for i in range(args.runs):
        names = list(engines)
        if i % 2:
            names.reverse()
        for g, events in enumerate(GROUPS):
            for name in names:
                directory, work, cmd = trial(name, f"run-{i+1}-group-{g+1}")
                stat = directory / "perf.csv"
                seconds = run([*affinity, "perf", "stat", "-x", ";", "--no-big-num",
                               "-o", str(stat), "-e", ",".join(events), "--", *cmd],
                              work, env, directory / "command.log", args.timeout)
                counters = parse_stat(stat.read_text(), events)
                row = {"engine": name, "run": i+1, "group": g+1, "wall_seconds": seconds,
                       "counters": counters}
                a, b = events
                row["ratio"] = ratio(counters, b, a)
                report["runs"].append(row)
                save()
                print(name, i+1, events, f"{seconds:.3f}s", row["ratio"], flush=True)
    for name in engines:
        directory, work, cmd = trial(name, "sampling")
        data = directory / "perf.data"
        run([*affinity, "perf", "record", "-q", "-e", "cycles:u", "-F", str(args.frequency),
             "-o", str(data), "--", *cmd], work, env, directory / "command.log", args.timeout)
        profile = directory / "hotspots.txt"
        with profile.open("wb") as stream:
            sp.run(["perf", "report", "--stdio", "--no-children", "--sort", "dso,symbol",
                    "--percent-limit", "0.5", "-i", str(data)], stdout=stream, stderr=sp.STDOUT,
                   env=env, check=True, timeout=args.timeout)
        report["samples"][name] = str(profile.relative_to(out))
        save()
    report["median_ratios"] = {
        name: {"/".join((events[1], events[0])): statistics.median(values) if values else None
               for g, events in enumerate(GROUPS, 1)
               for values in [[r["ratio"] for r in report["runs"]
                               if r["engine"] == name and r["group"] == g and r["ratio"] is not None]]}
        for name in engines
    }
    report["complete"] = True
    save()
    return 0


if __name__ == "__main__":
    try:
        sys.exit(main())
    except (OSError, ValueError, RuntimeError, sp.SubprocessError) as error:
        print(f"pdfTeX profile: {error}", file=sys.stderr)
        sys.exit(1)
