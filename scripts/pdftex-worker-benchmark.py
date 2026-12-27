#!/usr/bin/env python3
"""Compare ordinary, staged and isolated TikZ builds without adaptive calibration."""
import argparse
import importlib.util
import json
import os
from pathlib import Path
import shutil
import statistics
import subprocess as sp
import sys

SCRIPTS = Path(__file__).resolve().parent
spec = importlib.util.spec_from_file_location("benchmark", SCRIPTS / "latex-benchmark.py")
bench = importlib.util.module_from_spec(spec)
spec.loader.exec_module(bench)
MODES = ("stock", "staged", "isolated")


def tool_hashes():
    return {p.name: bench.sha(p) for p in sorted(
        [*SCRIPTS.glob("latex-*"), SCRIPTS / "pdftex-isolated-workers.py", SCRIPTS / "latex-shims" / "pdflatex", Path(__file__)])
        if p.is_file()}


def build_flags(mode, jobs):
    if mode not in MODES:
        raise ValueError(f"Unknown renderer: {mode}")
    if mode == "stock":
        return "stock", {}
    return "cached", {"LATEX_JOBS": str(jobs), "LATEX_ISOLATED_WORKERS":
                      "on" if mode == "isolated" else "off"}


def classify(log):
    return {"isolated_completed": "TikZ: isolated full-document workers completed" in log,
            "serial_recovery": any(marker in log for marker in (
                "retrying remaining targets sequentially", "serial retry",
                "using serial generation")),
            "staged": "TikZ: staged figures published" in log}


def equivalent(check):
    return bool(check and not check["different_pages"] and check["text_exact"]
                and not check["checkpoint_differences"])


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--document", action="append", required=True)
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--jobs", type=int, default=6)
    parser.add_argument("--runs", type=int, default=1, help="Independent cold repetitions")
    parser.add_argument("--warm-runs", type=int, default=0, help="Forced warm rebuilds per cold repetition")
    parser.add_argument("--timeout", type=int, default=2400)
    parser.add_argument("--dpi", type=int, default=120)
    args = parser.parse_args()
    root, out = SCRIPTS.parent, args.output.resolve()
    if out.exists() or out.is_relative_to(root):
        parser.error("Use a new output directory outside the repository")
    if min(args.runs, args.timeout, args.jobs) < 1 or args.warm_runs < 0 or not 36 <= args.dpi <= 600:
        parser.error("Invalid run count, worker count, timeout or DPI")
    env = {k: v for k, v in os.environ.items() if not k.startswith("LATEX_")}
    if os.environ.get("LATEX_TEXLIVE_BIN"):
        env["PATH"] = os.environ["LATEX_TEXLIVE_BIN"] + os.pathsep + env["PATH"]
    inventory = json.loads(sp.check_output([sys.executable, str(SCRIPTS / "latex-inventory.py"),
                                            str(root), "--json"], env=env))
    if len(set(args.document)) != len(args.document) or not set(args.document) <= {d["path"] for d in inventory}:
        parser.error("Select unique documents from the inventory")
    out.mkdir(parents=True)
    hashes = tool_hashes()
    environment = sp.check_output([sys.executable, str(SCRIPTS / "latex-adaptive.py"),
                                   "environment"], env=env, text=True).strip()
    report = {"version": 1, "kind": "worker-experiment-not-calibration",
              "revision": sp.check_output(["git", "-C", str(root), "rev-parse", "HEAD"],
                                           text=True).strip(),
              "tools": hashes, "environment_key": environment, "jobs": args.jobs,
              "dpi": args.dpi, "documents": []}

    def save():
        tmp = out / "report.tmp"
        tmp.write_text(json.dumps(report, indent=2) + "\n")
        tmp.replace(out / "report.json")

    def check_environment():
        current = sp.check_output([sys.executable, str(SCRIPTS / "latex-adaptive.py"),
                                   "environment"], env=env, text=True).strip()
        if tool_hashes() != hashes or current != environment:
            raise ValueError("Toolchain or scripts changed during experiment")

    save()
    for index, name in enumerate(args.document, 1):
        document = Path(name)
        directory = out / f"{index:02d}-{document.stem}"
        directory.mkdir()
        seed = directory / "seed"
        seed.mkdir()
        row = {"document": name, "status": "incomplete", "trials": []}
        report["documents"].append(row)
        try:
            row["source_sha256"] = bench.tracked_copy(root, document, seed)
            for i in range(args.runs):
                trial = directory / f"trial-{i+1}"
                trial.mkdir()
                paths = {}
                for mode in MODES:
                    path = trial / mode
                    shutil.copytree(seed, path)
                    logs = trial / (mode + "-logs")
                    logs.mkdir()
                    paths[mode] = (path, logs)
                for j in range(args.warm_runs + 1):
                    label = "cold" if j == 0 else f"warm-{j}"
                    run = {"repetition": i+1, "label": label, "runs": {}, "comparisons": {}}
                    row["trials"].append(run)
                    offset = (i+j) % len(MODES)
                    for mode in MODES[offset:] + MODES[:offset]:
                        renderer, flags = build_flags(mode, args.jobs)
                        path, logs = paths[mode]
                        result = bench.run_build(path, document, renderer, label, logs,
                                                 {**env, **flags}, args.timeout)
                        result.update(classify((logs / result["log"]).read_text(errors="replace")))
                        result["log"] = str((logs / result["log"]).relative_to(directory))
                        run["runs"][mode] = result
                        print(name, i+1, label, mode, result["seconds"], result["returncode"], flush=True)
                        save()
                        if result["returncode"] or (mode != "stock" and not result["format_used"]):
                            raise ValueError(f"Renderer failed or fell back: {mode}")
                    for mode in ("staged", "isolated"):
                        comparison = bench.compare(paths["stock"][0], paths[mode][0], document.stem,
                                                   paths[mode][1], label, args.dpi)
                        run["comparisons"][mode] = comparison
                        save()
                        if not equivalent(comparison):
                            raise ValueError(f"Output equivalence failed: {mode}")
                    check_environment()
            cold = [r for r in row["trials"] if r["label"] == "cold"]
            if not all(r["runs"]["isolated"]["isolated_completed"] and
                       not r["runs"]["isolated"]["serial_recovery"] for r in cold):
                raise ValueError("Cold isolation was not exercised without serial recovery")
            row["cold_median_seconds"] = {m: statistics.median(r["runs"][m]["seconds"] for r in cold)
                                          for m in MODES}
            row["status"] = "complete"
        except (OSError, ValueError, sp.SubprocessError) as error:
            row["error"] = str(error)
            print("INCOMPLETE:", name, error, flush=True)
        save()
    return int(any(r["status"] != "complete" for r in report["documents"]))


if __name__ == "__main__":
    sys.exit(main())
