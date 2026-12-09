#!/usr/bin/env python3
"""Train a trusted instrumented pdfTeX using independent local workloads."""
import argparse
import hashlib
import importlib.util
import json
import os
from pathlib import Path
import shutil
import signal
import subprocess as sp
import sys
import time

SCRIPTS = Path(__file__).resolve().parent
spec = importlib.util.spec_from_file_location("profile", SCRIPTS / "pdftex-profile.py")
profile = importlib.util.module_from_spec(spec)
spec.loader.exec_module(profile)
spec = importlib.util.spec_from_file_location("fastdump", SCRIPTS / "latex-fastdump.py")
fastdump = importlib.util.module_from_spec(spec)
spec.loader.exec_module(fastdump)


def load_manifest(path):
    data = json.loads(path.read_text())
    if not isinstance(data, dict) or set(data) != {"workloads"}:
        raise ValueError("Expected a manifest with a workloads array")
    workloads = data["workloads"]
    if not isinstance(workloads, list) or not workloads:
        raise ValueError("At least one training workload is required")
    names = set()
    normalized = []
    for row in workloads:
        if not isinstance(row, dict) or set(row) != {"name", "seed", "args", "repeat"}:
            raise ValueError("Each workload requires name, seed, args and repeat")
        name, seed, args, repeat = (row[k] for k in ("name", "seed", "args", "repeat"))
        if (not isinstance(name, str) or not name or not all(
                c.isascii() and (c.isalnum() or c in "_-") for c in name) or name in names):
            raise ValueError("Use unique simple workload names")
        if not isinstance(seed, str) or not Path(seed).is_absolute() or not Path(seed).is_dir():
            raise ValueError(f"Invalid absolute seed directory: {name}")
        if (not isinstance(args, list) or not args or
                not all(isinstance(a, str) and a and "\0" not in a for a in args)):
            raise ValueError(f"Invalid pdfTeX arguments: {name}")
        if type(repeat) is not int or not 1 <= repeat <= 100:
            raise ValueError(f"Repeat must be an integer from 1 to 100: {name}")
        names.add(name)
        normalized.append({**row, "seed": str(Path(seed).resolve())})
    return normalized


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--engine", type=Path, required=True)
    parser.add_argument("--manifest", type=Path, required=True)
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--timeout", type=int, default=1200)
    args = parser.parse_args()
    engine, out = args.engine.resolve(), args.output.resolve()
    workloads = load_manifest(args.manifest)
    if not engine.is_file() or not os.access(engine, os.X_OK) or args.timeout < 1:
        parser.error("Use an executable engine and positive timeout")
    if (out.exists() or out.is_relative_to(SCRIPTS.parent) or
            any(out.is_relative_to(Path(row["seed"])) for row in workloads)):
        parser.error("Use a new output directory outside every seed and the repository")
    env = fastdump.tex_environment()
    for key in ("GCOV_PREFIX", "GCOV_PREFIX_STRIP"):
        env.pop(key, None)
    env.update(LC_ALL="C", TZ="UTC", SOURCE_DATE_EPOCH="1767225600", FORCE_SOURCE_DATE="1")
    out.mkdir(parents=True)
    report = {"version": 1, "engine_sha256": profile.digest(engine),
              "manifest_sha256": profile.digest(args.manifest), "workloads": []}

    def save():
        tmp = out / "report.tmp"
        tmp.write_text(json.dumps(report, indent=2) + "\n")
        tmp.replace(out / "report.json")

    save()
    for row in workloads:
        seed = Path(row["seed"])
        source_hash = profile.snapshot_digest(seed)
        item = {**row, "seed_sha256": source_hash, "runs": []}
        report["workloads"].append(item)
        save()
        for i in range(row["repeat"]):
            trial = out / row["name"] / str(i+1)
            trial.parent.mkdir(exist_ok=True)
            shutil.copytree(seed, trial, symlinks=True)
            if profile.snapshot_digest(trial) != source_hash:
                raise ValueError(f"Training seed changed: {row['name']}")
            log = trial.parent / f"{i+1}.log"
            seconds = profile.run([str(engine), *row["args"]], trial, env, log, args.timeout)
            item["runs"].append({"seconds": seconds})
            save()
            print(row["name"], i+1, f"{seconds:.3f}s", flush=True)
    report["complete"] = True
    save()
    return 0


if __name__ == "__main__":
    try:
        sys.exit(main())
    except (OSError, ValueError, RuntimeError, sp.SubprocessError) as error:
        print(f"PGO training: {error}", file=sys.stderr)
        sys.exit(1)
