#!/usr/bin/env python3
"""Experimental explicit dependency graph for native box cache invalidation.

This is a planner, not a TeX parser or renderer. A manifest is a trusted
declaration of already validated, context-independent box workloads.
"""
import argparse
import hashlib
import json
from pathlib import Path, PurePosixPath
import re
import sys

SCHEMA = 1
NAME = re.compile(r"[A-Za-z][A-Za-z0-9_-]*")
SHA = re.compile(r"[0-9a-f]{64}")
MAX_BYTES = 16 * 1024 * 1024


def read_json(path):
    if path.stat().st_size > MAX_BYTES:
        raise ValueError("Manifest or state too large")
    return json.loads(path.read_text())


def file_name(value):
    if not isinstance(value, str) or not value:
        raise ValueError("Expected relative dependency path")
    path = PurePosixPath(value)
    if path.is_absolute() or path.as_posix() != value or any(
            p in (".", "..") for p in path.parts) or not path.parts or "\\" in value:
        raise ValueError(f"Unsupported dependency path: {value}")
    return value


def unique_list(value, validator):
    if not isinstance(value, list):
        raise ValueError("Expected dependency array")
    result = [validator(v) for v in value]
    if len(set(result)) != len(result):
        raise ValueError("Duplicate dependency")
    return sorted(result)


def box_name(value):
    if not isinstance(value, str) or not NAME.fullmatch(value):
        raise ValueError("Invalid box identifier")
    return value


def normalize(data):
    if not isinstance(data, dict) or set(data) != {"version", "context_sha256", "shared", "boxes"}:
        raise ValueError("Invalid manifest fields")
    if type(data["version"]) is not int or data["version"] != SCHEMA:
        raise ValueError("Unsupported manifest version")
    context = data["context_sha256"]
    if not isinstance(context, str) or not SHA.fullmatch(context):
        raise ValueError("Expected SHA-256 of validated format/toolchain context")
    shared = unique_list(data["shared"], file_name)
    if not shared:
        raise ValueError("At least one shared preamble/context input required")
    boxes = data["boxes"]
    if not isinstance(boxes, dict) or not boxes:
        raise ValueError("Expected nonempty box mapping")
    normalized = {}
    for key, row in boxes.items():
        name = box_name(key)
        if not isinstance(row, dict) or set(row) != {"source", "inputs", "depends_on"}:
            raise ValueError(f"Invalid box fields: {name}")
        source = file_name(row["source"])
        inputs = unique_list(row["inputs"], file_name)
        dependencies = unique_list(row["depends_on"], box_name)
        if source in inputs or name in dependencies:
            raise ValueError(f"Redundant or self dependency: {name}")
        normalized[name] = {"source": source, "inputs": inputs, "depends_on": dependencies}
    for name, row in normalized.items():
        if not set(row["depends_on"]) <= normalized.keys():
            raise ValueError(f"Unknown box dependency: {name}")
    # Kahn's algorithm avoids recursion depth dependence on graph size.
    remaining = set(normalized)
    ordered = []
    while remaining:
        ready = sorted(n for n in remaining if not (set(normalized[n]["depends_on"]) & remaining))
        if not ready:
            raise ValueError("Cyclic box dependencies")
        ordered.extend(ready)
        remaining.difference_update(ready)
    return {"version": SCHEMA, "context_sha256": context, "shared": shared,
            "boxes": normalized}, ordered


def digest(root, relative):
    path = root
    for part in PurePosixPath(relative).parts:
        path = path / part
        if path.is_symlink():
            raise ValueError(f"Symlinked dependency: {relative}")
    if not path.is_file() or not path.resolve().is_relative_to(root):
        raise ValueError(f"Missing or unsupported dependency: {relative}")
    before = path.stat()
    with path.open("rb") as stream:
        value = hashlib.file_digest(stream, "sha256").hexdigest()
    after = path.stat()
    attrs = ("st_dev", "st_ino", "st_size", "st_mtime_ns", "st_ctime_ns")
    if any(getattr(before, a) != getattr(after, a) for a in attrs):
        raise ValueError(f"Dependency changed during hashing: {relative}")
    return value


def snapshot(root, data):
    root = root.resolve()
    if not root.is_dir():
        raise ValueError("Invalid dependency root")
    graph, order = normalize(data)
    paths = set(graph["shared"])
    for row in graph["boxes"].values():
        paths.add(row["source"])
        paths.update(row["inputs"])
    hashes = {p: digest(root, p) for p in sorted(paths)}
    if any(digest(root, p) != h for p, h in hashes.items()):
        raise ValueError("Dependencies changed during snapshot")
    return {"version": SCHEMA, "graph": graph, "order": order, "files": hashes}


def validate_state(state):
    if not isinstance(state, dict) or set(state) != {"version", "graph", "order", "files"}:
        raise ValueError("Invalid snapshot fields")
    graph, order = normalize(state["graph"])
    if state["version"] != SCHEMA or graph != state["graph"] or order != state["order"]:
        raise ValueError("Invalid snapshot schema or topology")
    expected = set(graph["shared"])
    for row in graph["boxes"].values():
        expected.add(row["source"])
        expected.update(row["inputs"])
    files = state["files"]
    if (not isinstance(files, dict) or set(files) != expected or
            not all(isinstance(h, str) and SHA.fullmatch(h) for h in files.values())):
        raise ValueError("Incomplete or invalid dependency hashes")


def plan(old, current):
    validate_state(current)
    validate_state(old)
    a, b = old["graph"], current["graph"]
    if a != b:
        return {"action": "rebuild", "reason": "Context or dependency topology changed",
                "boxes": current["order"]}
    changed = sorted(p for p, h in current["files"].items() if old["files"][p] != h)
    if set(changed) & set(b["shared"]):
        return {"action": "rebuild", "reason": "Shared format dependency changed",
                "boxes": current["order"], "changed_files": changed}
    dirty = set()
    for name in current["order"]:
        row = b["boxes"][name]
        if (set(changed) & {row["source"], *row["inputs"]} or
                dirty.intersection(row["depends_on"])):
            dirty.add(name)
    return {"action": "update" if dirty else "reuse",
            "reason": "Local dependency changes" if dirty else "Declared dependencies unchanged",
            "boxes": [n for n in current["order"] if n in dirty], "changed_files": changed}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("action", choices=["capture", "plan"])
    parser.add_argument("--root", type=Path, required=True)
    parser.add_argument("--manifest", type=Path, required=True)
    parser.add_argument("--state", type=Path, required=True)
    args = parser.parse_args()
    current = snapshot(args.root, read_json(args.manifest))
    if args.action == "capture":
        # Capture only after the caller has validated the format and replay.
        with args.state.open("x") as stream:
            json.dump(current, stream, indent=2, sort_keys=True)
            stream.write("\n")
    else:
        print(json.dumps(plan(read_json(args.state), current), indent=2))
    return 0


if __name__ == "__main__":
    try:
        sys.exit(main())
    except (OSError, ValueError, TypeError, KeyError) as error:
        print(json.dumps({"action": "ordinary", "reason": str(error), "boxes": []}))
        sys.exit(1)
