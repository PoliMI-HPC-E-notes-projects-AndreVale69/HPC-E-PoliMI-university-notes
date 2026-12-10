#!/usr/bin/env python3
"""Compare sampled forward and inverse SyncTeX queries in benchmark copies."""
import argparse
import gzip
import hashlib
import json
from pathlib import Path
import re
import subprocess as sp
import sys
from collections import Counter

FORWARD = ("Page", "x", "y", "h", "v", "W", "H")
REVERSE = ("Input", "Line", "Column")


def relative_input(name, directory):
    path = (directory / name).resolve()
    return str(path.relative_to(directory)) if path.is_relative_to(directory) else str(path)


def input_tags(directory, stem):
    plain = directory / (stem + ".synctex")
    packed = directory / (stem + ".synctex.gz")
    if plain.is_file():
        stream = plain.open(encoding="utf-8", errors="surrogateescape")
    elif packed.is_file():
        stream = gzip.open(packed, "rt", encoding="utf-8", errors="surrogateescape")
    else:
        raise ValueError(f"Missing SyncTeX output: {directory / stem}")
    tags = {}
    with stream:
        for line in stream:
            # TeX emits additional Input records as included files are
            # opened, including after the Content marker.
            if line.startswith("Input:"):
                _, _, name = line.rstrip("\r\n").split(":", 2)
                relative = relative_input(name, directory)
                if not Path(relative).is_absolute() and relative.endswith(".tex"):
                    tags.setdefault(relative, name)
    return tags


def sample(items, limit):
    """Deterministic evenly spaced sample; zero means exhaustive."""
    if not limit or len(items) <= limit:
        return items
    if limit == 1:
        return items[len(items) // 2:len(items) // 2 + 1]
    return [items[i * (len(items) - 1) // (limit - 1)] for i in range(limit)]


def source_lines(path, main):
    started = not main
    lines = []
    for number, line in enumerate(path.read_text(encoding="utf-8", errors="surrogateescape").splitlines(), 1):
        content = line.strip()
        if not content or content.startswith("%"):
            continue
        if main and not started:
            if re.search(r"\\begin\s*\{document\}", content):
                started = True
            continue
        if main and re.search(r"\\end\s*\{document\}", content):
            break
        lines.append(number)
    return lines


def parse_results(output, fields, directory):
    if "SyncTeX result begin" not in output:
        if "SyncTeX result end" in output or "Output:" in output:
            raise ValueError("Malformed SyncTeX result")
        return []
    if "SyncTeX result end" not in output:
        raise ValueError("Truncated SyncTeX result")
    results = []
    for block in output.split("Output:")[1:]:
        data = dict(line.split(":", 1) for line in block.splitlines() if ":" in line)
        if not all(key in data for key in fields):
            raise ValueError("Incomplete SyncTeX result fields")
        if "Input" in fields:
            data["Input"] = relative_input(data["Input"], directory)
        results.append(tuple(data[key] for key in fields))
    if not results:
        raise ValueError("Empty SyncTeX result block")
    return sorted(results)


def query(directory, args, fields):
    proc = sp.run(["synctex", *args], cwd=directory, text=True,
                  encoding="utf-8", errors="surrogateescape", capture_output=True,
                  check=True, timeout=30)
    return parse_results(proc.stdout, fields, directory)


def batch_queries(directory, pdf, requests, fields, helper):
    """Run one native scanner per batch, preserving the CLI result schema."""
    commands = []
    for args in requests:
        if fields == FORWARD:
            line, column, name = args[2].split(":", 2)
            values = ("V", line, column, name)
        else:
            page, x, y, _ = args[2].split(":", 3)
            values = ("E", page, x, y)
        if any(any(c in value for c in "\t\r\n\0") for value in values):
            raise ValueError("Unsupported control character in batch query")
        commands.append("\t".join(values))
    if not commands:
        return []
    proc = sp.run([str(helper), pdf], cwd=directory, text=True,
                  encoding="utf-8", errors="surrogateescape",
                  input="\n".join(commands) + "\n", capture_output=True,
                  check=True, timeout=max(30, len(commands) * 2))
    results, block = [], None
    for line in proc.stdout.splitlines():
        if line.startswith("BEGIN "):
            if block is not None or line != f"BEGIN {len(results)}":
                raise ValueError("Invalid SyncTeX batch start")
            block = []
        elif line.startswith("END "):
            if block is None or line != f"END {len(results)}":
                raise ValueError("Invalid SyncTeX batch end")
            results.append(parse_results("\n".join(block), fields, directory))
            block = None
        elif block is not None:
            block.append(line)
        elif line and line != "Negative width" and not line.startswith("SyncTeX Warning:"):
            raise ValueError("Unexpected SyncTeX batch output")
    if block is not None or len(results) != len(requests):
        raise ValueError("Incomplete SyncTeX batch")
    return results


def query_many(directory, pdf, requests, fields, helper=None, verify=False):
    if helper is None:
        return [query(directory, args, fields) for args in requests]
    results = batch_queries(directory, pdf, requests, fields, helper)
    if verify:
        for i, (args, actual) in enumerate(zip(requests, results)):
            expected = query(directory, args, fields)
            if actual != expected:
                raise ValueError(f"Native batch differs from SyncTeX CLI at query {i}: {args}")
    return results


def compare_pair(pair, document, line_limit=12, point_limit=500,
                 helper=None, verify=False, *, transformed=None):
    # Only explicit research callers may compare line-preserving transformed sources.
    # The ordinary verifier still rejects every differing source.
    transformed = transformed or {}
    seen_transformed = set()
    dirs = {mode: (pair / mode).resolve() for mode in ("stock", "cached")}
    pdf = Path(document).with_suffix(".pdf").name
    stem = Path(document).stem
    main = Path(document).name
    for directory in dirs.values():
        if not (directory / pdf).is_file():
            raise ValueError(f"Missing PDF: {directory / pdf}")
    tags = {mode: input_tags(directory, stem) for mode, directory in dirs.items()}
    files = sorted(set(tags["stock"]) | set(tags["cached"]) | {main})
    forward, reverse = Counter(), Counter()
    mismatches, excluded, coverage = [], [], []
    points = set()

    def record(kind, key, a, b, counts):
        counts["queries"] += 1
        if not a and not b:
            counts["both_empty"] += 1
        elif a == b:
            counts["exact"] += 1
        else:
            counts["mismatch"] += 1
            mismatches.append({"kind": kind, "query": key, "stock": a, "cached": b})

    forward_keys = []
    forward_requests = {mode: {} for mode in dirs}
    for name in files:
        paths = {mode: directory / name for mode, directory in dirs.items()}
        if not all(path.is_file() for path in paths.values()):
            if name == main:
                raise ValueError(f"Missing main source: {name}")
            excluded.append(name)
            continue
        original, candidate = (paths[mode].read_bytes() for mode in ("stock", "cached"))
        if original != candidate:
            allowed = transformed.get(name)
            if (not allowed or allowed["stock_sha256"] != hashlib.sha256(original).hexdigest()
                    or allowed["cached_sha256"] != hashlib.sha256(candidate).hexdigest()
                    or len(original.splitlines()) != len(candidate.splitlines())):
                raise ValueError(f"Different source inputs: {name}")
            seen_transformed.add(name)
        candidates = source_lines(paths["stock"], name == main)
        lines = sample(candidates, line_limit)
        if name in transformed:
            required = transformed[name]["required_lines"]
            if not set(required) <= set(candidates):
                raise ValueError(f"Invalid required source lines: {name}")
            lines = sorted(set(lines) | set(required))
        coverage.append({"source": name, "eligible_lines": len(candidates), "sampled_lines": len(lines)})
        for line in lines:
            key = (name, line)
            forward_keys.append(key)
            for mode in dirs:
                tag = tags[mode].get(name)
                if tag:
                    forward_requests[mode][key] = ["view", "-i", f"{line}:0:{tag}", "-o", pdf]

    if seen_transformed != set(transformed):
        raise ValueError("Missing or unchanged declared transformed source")
    forward_results = {}
    for mode, directory in dirs.items():
        requests = forward_requests[mode]
        answers = query_many(directory, pdf, list(requests.values()), FORWARD, helper, verify)
        forward_results[mode] = dict(zip(requests, answers))
    for key in forward_keys:
        a, b = (forward_results[mode].get(key, []) for mode in dirs)
        record("forward", list(key), a, b, forward)
        points.update(result[:3] for result in a + b)

    selected = sample(sorted(points), point_limit)
    requests = [["edit", "-o", ":".join((*point, pdf))] for point in selected]
    results = {mode: query_many(directory, pdf, requests, REVERSE, helper, verify)
               for mode, directory in dirs.items()}
    for point, a, b in zip(selected, results["stock"], results["cached"]):
        record("reverse", point, a, b, reverse)

    # Empty queries never count as successful mappings. A document without
    # at least one successful query in each direction cannot establish parity.
    passed = all(counts["exact"] and not counts["mismatch"] for counts in (forward, reverse))
    return {"document": document, "passed": bool(passed), "forward": dict(forward),
            "reverse": dict(reverse), "candidate_reverse_points": len(points),
            "coverage": coverage, "excluded_unpaired_inputs": excluded,
            "transformed_sources": transformed, "mismatches": mismatches}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    source = parser.add_mutually_exclusive_group(required=True)
    source.add_argument("--pair", type=Path, help="Directory containing stock/ and cached/")
    source.add_argument("--benchmark", type=Path, help="Completed latex-benchmark.py output directory")
    parser.add_argument("--document", help="Main source name for --pair")
    parser.add_argument("--lines-per-file", type=int, default=12, help="0 for all eligible lines")
    parser.add_argument("--reverse-points", type=int, default=500, help="0 for all candidate points")
    parser.add_argument("--batch-helper", type=Path, help="Trusted optional native SyncTeX batch helper")
    parser.add_argument("--verify-batch", action="store_true", help="Compare every native query with the installed CLI")
    parser.add_argument("--output", type=Path, required=True, help="New JSON report path")
    args = parser.parse_args()
    if min(args.lines_per_file, args.reverse_points) < 0:
        parser.error("Sampling limits cannot be negative")
    if bool(args.pair) != bool(args.document):
        parser.error("--document is required only with --pair")
    if args.verify_batch and not args.batch_helper:
        parser.error("--verify-batch requires --batch-helper")
    if args.batch_helper:
        args.batch_helper = args.batch_helper.resolve()
    if args.output.exists():
        parser.error("--output must not already exist")
    if args.pair:
        pairs = [(args.pair, args.document, True)]
    else:
        rows = json.loads((args.benchmark / "report.json").read_text())["documents"]
        pairs = [(args.benchmark / f"{i:02d}-{Path(row['document']).stem}",
                  row["document"], row["status"] == "complete" and
                  bool(row["runs"]["cached"]) and row["runs"]["cached"][-1]["format_used"])
                 for i, row in enumerate(rows, 1)]
    reports = []
    for pair, document, eligible in pairs:
        try:
            if not eligible:
                raise ValueError("Incomplete benchmark or cached renderer fell back to stock")
            result = compare_pair(pair, document, args.lines_per_file, args.reverse_points,
                                  args.batch_helper, args.verify_batch)
        except (OSError, ValueError, sp.SubprocessError) as error:
            result = {"document": document, "passed": False, "error": str(error)}
        reports.append(result)
        print(f"{document}: {'PASS' if result['passed'] else 'FAIL'} "
              f"forward={result.get('forward', {})} reverse={result.get('reverse', {})} "
              f"{result.get('error', '')}", flush=True)
    with args.output.open("x", encoding="utf-8") as stream:
        json.dump({"version": 1, "lines_per_file": args.lines_per_file,
                   "reverse_points": args.reverse_points,
                   "query_backend": "native-batch" if args.batch_helper else "cli",
                   "verified_against_cli": bool(args.verify_batch), "documents": reports}, stream, indent=2)
        stream.write("\n")
    return int(not reports or not all(row["passed"] for row in reports))


if __name__ == "__main__":
    sys.exit(main())
