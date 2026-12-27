#!/usr/bin/env python3
"""Compare ordinary and precompiled builds in independent tracked-source copies."""
import argparse
import hashlib
import json
import math
import os
from pathlib import Path
import shutil
import signal
import platform
import statistics
import subprocess as sp
import sys
import time

SCRIPTS = Path(__file__).resolve().parent
CHECKPOINTS = {".aux", ".toc", ".out", ".bbl", ".idx", ".ind", ".lof", ".lot", ".lol"}
TUNING = "LATEX_"


def sha(path):
    with path.open("rb") as stream:
        return hashlib.file_digest(stream, "sha256").hexdigest()


def tracked_copy(root, document, destination):
    """Copy only tracked files under the document directory; no existing caches."""
    parent = document.parent
    files = sp.check_output(
        ["git", "-C", str(root), "ls-files", "-z", "--", str(parent)]
    ).decode("utf-8", "surrogateescape").split("\0")
    manifest = {}
    for name in sorted(set(files) - {""}):
        relative = Path(name)
        src = root / relative
        if relative == document.with_suffix(".pdf"):
            continue
        if src.is_symlink() or not src.is_file() or not src.resolve().is_relative_to(root):
            raise ValueError(f"Unsupported tracked input: {relative}")
        dest = destination / relative.relative_to(parent)
        dest.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(src, dest)
        manifest[str(relative)] = sha(dest)
        if sha(src) != manifest[str(relative)]:
            raise ValueError(f"Input changed during copy: {relative}")
    if not (destination / document.name).is_file():
        raise ValueError(f"Missing tracked document: {document}")
    # Recheck the whole copied set: a previously copied input might have
    # changed while a later input was being copied.
    for name, digest in manifest.items():
        if sha(root / name) != digest:
            raise ValueError(f"Input changed during snapshot: {name}")
    return hashlib.sha256(json.dumps(manifest, sort_keys=True).encode()).hexdigest()


def raster_hashes(pdf, dpi, error_log):
    """Hash one P6 page at a time; memory use is bounded by the read chunk."""
    pages = []
    with error_log.open("wb") as errors:
        proc = sp.Popen(["pdftoppm", "-r", str(dpi), str(pdf)],
                        stdout=sp.PIPE, stderr=errors)
        try:
            stream = proc.stdout
            while magic := stream.readline(32):
                if magic != b"P6\n":
                    raise ValueError(f"Unexpected PPM header: {magic!r}")
                dims = stream.readline(128).split()
                if len(dims) != 2 or stream.readline(32) != b"255\n":
                    raise ValueError("Unsupported PPM page layout")
                width, height = map(int, dims)
                if width <= 0 or height <= 0:
                    raise ValueError("Invalid raster dimensions")
                remain = width * height * 3
                digest = hashlib.sha256()
                while remain:
                    data = stream.read(min(remain, 1024 * 1024))
                    if not data:
                        raise ValueError("Truncated raster page")
                    digest.update(data)
                    remain -= len(data)
                pages.append((width, height, digest.hexdigest()))
            if proc.wait():
                raise ValueError(f"pdftoppm failed: {error_log}")
        finally:
            if proc.poll() is None:
                proc.kill()
            proc.wait()
            proc.stdout.close()
    if not pages:
        raise ValueError("PDF produced no raster pages")
    return pages


def checkpoints(directory, figures=False):
    return {str(p.relative_to(directory)): sha(p)
            for p in directory.rglob("*")
            if p.is_file() and p.suffix in CHECKPOINTS
            and (("tikz-cache" in p.relative_to(directory).parts) == figures)}


def compare(stock, cached, stem, output, label, dpi):
    texts, rasters = [], []
    for mode, directory in (("stock", stock), ("cached", cached)):
        pdf = directory / (stem + ".pdf")
        txt = output / f"{label}-{mode}.txt"
        sp.run(["pdftotext", "-layout", str(pdf), str(txt)], check=True)
        texts.append(sha(txt))
        rasters.append(raster_hashes(pdf, dpi, output / f"{label}-{mode}-raster.log"))
    a, b = rasters
    differences = [i + 1 for i in range(max(len(a), len(b)))
                   if i >= len(a) or i >= len(b) or a[i] != b[i]]
    ca, cb = checkpoints(stock), checkpoints(cached)
    ck_diff = sorted(k for k in ca.keys() | cb.keys() if ca.get(k) != cb.get(k))
    fa, fb = checkpoints(stock, figures=True), checkpoints(cached, figures=True)
    fig_diff = sorted(k for k in fa.keys() | fb.keys() if fa.get(k) != fb.get(k))
    return {"dpi": dpi, "stock_pages": len(a), "cached_pages": len(b),
            "different_pages": differences, "text_exact": texts[0] == texts[1],
            "checkpoint_differences": ck_diff,
            "figure_worker_checkpoint_differences": fig_diff}


def recommend(row):
    """A local recommendation only; never change a build policy automatically."""
    if row.get("status") != "complete":
        return {"policy": "stock", "reason": "Incomplete benchmark"}
    stock_runs, cached_runs = row["runs"]["stock"], row["runs"]["cached"]
    expected = {"cold", *(f"warm-{i}" for i in range(1, len(stock_runs)))}
    if not stock_runs or len(stock_runs) != len(cached_runs) or set(row["comparisons"]) != expected:
        return {"policy": "stock", "reason": "Incomplete benchmark"}
    for check in row["comparisons"].values():
        if check["different_pages"] or not check["text_exact"] or check["checkpoint_differences"]:
            return {"policy": "stock", "reason": "Output equivalence not established"}
    if not all(run["format_used"] for run in cached_runs):
        return {"policy": "stock", "reason": "Format fallback or missing format"}
    if any(run.get("returncode", 0) != 0 or not math.isfinite(run["seconds"]) or run["seconds"] <= 0
           for run in stock_runs + cached_runs):
        return {"policy": "stock", "reason": "Invalid measurement"}
    a = [r["seconds"] for r in stock_runs[1:]]
    b = [r["seconds"] for r in cached_runs[1:]]
    if min(len(a), len(b)) < 3:
        return {"policy": "undetermined", "reason": "At least three warm runs per renderer required"}
    stock, cached = statistics.median(a), statistics.median(b)
    gain = stock - cached
    result = {"stock_median": stock, "cached_median": cached,
              "warm_saving_seconds": round(gain, 3),
              "warm_saving_fraction": round(gain / stock, 4)}
    if gain < 0.5 or gain / stock < 0.1:
        return {**result, "policy": "stock", "reason": "Warm benefit below 0.5 s or 10%"}
    cold_cost = max(0, row["runs"]["cached"][0]["seconds"] - row["runs"]["stock"][0]["seconds"])
    return {**result, "policy": "cached", "reason": "Validated measurable benefit",
            "warm_builds_to_break_even": math.ceil(cold_cost / gain)}


def run_build(directory, document, mode, label, output, env, timeout, *, force=True):
    log = output / f"{label}-{mode}.log"
    build_env = {**env, "LATEX_PREAMBLE": "off" if mode == "stock" else "auto",
                 "LATEX_FORCE": "1" if force else "0"}
    start = time.monotonic()
    with log.open("wb") as stream:
        # A timed-out latexmk can leave TeX, make and shell-escape children.
        # Isolate the process group and terminate only our own subprocesses.
        proc = sp.Popen(["bash", str(SCRIPTS / "latex-build.sh"), "full",
                         str(directory / document.name)], env=build_env,
                        stdout=stream, stderr=sp.STDOUT, start_new_session=True)
        try:
            rc = proc.wait(timeout=timeout)
        except (sp.TimeoutExpired, KeyboardInterrupt) as error:
            try:
                os.killpg(proc.pid, signal.SIGTERM)
                time.sleep(0.2)
                os.killpg(proc.pid, signal.SIGKILL)
            except ProcessLookupError:
                pass
            proc.wait()
            if isinstance(error, KeyboardInterrupt):
                raise
            rc = 124
    elapsed = round(time.monotonic() - start, 3)
    with log.open("rb") as stream:
        fallback = any(b"format generation failed" in line or b"format replay failed" in line
                       for line in stream)
    used = (mode == "cached" and rc == 0
            and (directory / f".{document.stem}.fmt.sha256").is_file()
            and not fallback)
    return {"seconds": elapsed, "returncode": rc, "format_used": used,
            "log": log.name}


def benchmark(root, document, output, args, env):
    row = {"document": str(document), "status": "incomplete", "runs": {"stock": [], "cached": []},
           "comparisons": {}}
    try:
        seed = output / "seed"
        seed.mkdir()
        row["source_sha256"] = tracked_copy(root, document, seed)
        dirs = {m: output / m for m in ("stock", "cached")}
        for d in dirs.values():
            shutil.copytree(seed, d)
        shutil.rmtree(seed)
        for i in range(args.warm_runs + 1):
            label = "cold" if i == 0 else f"warm-{i}"
            # Alternate order to reduce systematic order bias; no concurrent builds.
            for mode in (("stock", "cached") if i % 2 == 0 else ("cached", "stock")):
                run = run_build(dirs[mode], document, mode, label, output, env, args.timeout)
                row["runs"][mode].append(run)
                print(f"{document}: {label} {mode} {run['seconds']:.3f}s rc={run['returncode']}", flush=True)
                if run["returncode"]:
                    raise ValueError(f"{label} {mode} failed; see {run['log']}")
            # Check every compared pair, not just the final result.
            comparison = compare(dirs["stock"], dirs["cached"], document.stem, output, label, args.dpi)
            row["comparisons"][label] = comparison
            print(f"  {comparison['stock_pages']} pages; "
                  f"{len(comparison['different_pages'])} raster differences; "
                  f"text exact={comparison['text_exact']}; "
                  f"{len(comparison['checkpoint_differences'])} checkpoint differences", flush=True)
        if all(r["format_used"] for r in row["runs"]["cached"]):
            directory = dirs["cached"]
            manifest = directory / f".{document.stem}.fmt.inputs.json"
            row["calibration"] = json.loads(sp.check_output(
                [sys.executable, str(SCRIPTS / "latex-adaptive.py"), "capture",
                 document.name, str(manifest)], cwd=directory, env=env))
        row["status"] = "complete"
    except (OSError, ValueError, sp.SubprocessError) as error:
        row["error"] = str(error)
        print(f"  INCOMPLETE: {error}", flush=True)
    row["recommendation"] = recommend(row)
    return row


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--root", type=Path, default=SCRIPTS.parent)
    parser.add_argument("--output", type=Path, required=True, help="New directory outside the repository")
    parser.add_argument("--document", action="append", help="Tracked root path (repeatable); default: all roots")
    parser.add_argument("--warm-runs", type=int, default=3)
    parser.add_argument("--dpi", type=int, default=120)
    parser.add_argument("--timeout", type=int, default=600, help="Seconds per build")
    args = parser.parse_args()
    root, output = args.root.resolve(), args.output.resolve()
    if output.is_relative_to(root) or output.exists():
        parser.error("--output must be a new directory outside the repository")
    if args.warm_runs < 0 or not 36 <= args.dpi <= 600 or args.timeout < 1:
        parser.error("Invalid warm run count, DPI or timeout")
    env = {k: v for k, v in os.environ.items() if not k.startswith(TUNING)}
    if os.environ.get("LATEX_TEXLIVE_BIN"):
        env["PATH"] = os.environ["LATEX_TEXLIVE_BIN"] + os.pathsep + env["PATH"]
    for cmd in ("git", "bash", "pdftoppm", "pdftotext", "pdflatex", "pdftex", "latexmk", "kpsewhich"):
        if not shutil.which(cmd, path=env["PATH"]):
            parser.error(f"Missing command: {cmd}")
    rows = json.loads(sp.check_output([sys.executable, str(SCRIPTS / "latex-inventory.py"),
                                       str(root), "--json"], env=env))
    known = {r["path"] for r in rows}
    documents = args.document or sorted(known)
    if not set(documents) <= known or len(documents) != len(set(documents)):
        parser.error("Select unique paths reported by latex-inventory.py")
    output.mkdir(parents=True)
    report = {"version": 2, "revision": sp.check_output(["git", "-C", str(root), "rev-parse", "HEAD"], text=True).strip(),
              "engine": sp.check_output(["pdflatex", "--version"], env=env, text=True).splitlines()[0],
              "tool_sha256": {p.name: sha(p) for p in sorted([*SCRIPTS.glob("latex-*"), SCRIPTS / "pdftex-isolated-workers.py", SCRIPTS / "latex-shims" / "pdflatex"]) if p.is_file()},
              "environment_key": sp.check_output(
                  [sys.executable, str(SCRIPTS / "latex-adaptive.py"), "environment"],
                  env=env, text=True).strip(),
              "platform": {"system": platform.system(), "machine": platform.machine(),
                           "processor": platform.processor(), "logical_cpus": os.cpu_count()},
              "warm_runs": args.warm_runs, "dpi": args.dpi, "documents": []}
    for i, name in enumerate(documents, 1):
        document = Path(name)
        dest = output / f"{i:02d}-{document.stem}"
        dest.mkdir()
        result = benchmark(root, document, dest, args, env)
        # Never publish a usable calibration if the implementation changed
        # during the measurements.
        current_tools = {p.name: sha(p) for p in sorted([*SCRIPTS.glob("latex-*"), SCRIPTS / "pdftex-isolated-workers.py", SCRIPTS / "latex-shims" / "pdflatex"]) if p.is_file()}
        current_env = sp.check_output(
            [sys.executable, str(SCRIPTS / "latex-adaptive.py"), "environment"],
            env=env, text=True).strip()
        if current_tools != report["tool_sha256"] or current_env != report["environment_key"]:
            result["status"] = "incomplete"
            result["error"] = "Toolchain or scripts changed during benchmark"
            result["recommendation"] = recommend(result)
        report["documents"].append(result)
        tmp = output / "report.tmp"
        tmp.write_text(json.dumps(report, indent=2) + "\n")
        os.replace(tmp, output / "report.json")
        print(f"  Recommendation: {result['recommendation']['policy']}", flush=True)
    return int(any(r["status"] != "complete" or r["recommendation"]["reason"] == "Output equivalence not established"
                   for r in report["documents"]))


if __name__ == "__main__":
    sys.exit(main())
