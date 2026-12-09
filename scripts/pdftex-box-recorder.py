#!/usr/bin/env python3
"""Audit native-box recorder traces against an explicit dependency declaration.

Recorder observations are lower bounds on dependencies, not proof of
context independence. Keep initial dump observations across redumps.
"""
import argparse
import hashlib
import importlib.util
import json
from pathlib import Path
import sys

SCRIPTS = Path(__file__).resolve().parent
spec = importlib.util.spec_from_file_location("deps", SCRIPTS / "pdftex-box-deps.py")
deps = importlib.util.module_from_spec(spec)
spec.loader.exec_module(deps)


def resolve_path(cwd, name):
    path = Path(name)
    if not path.is_absolute():
        path = cwd / path
    # Reject symlinks before canonicalization so retargeting cannot go unnoticed.
    for p in (path, *path.parents):
        if p.is_symlink():
            raise ValueError(f"Symlink in recorder path: {path}")
    return path.resolve()


def parse_recorder(path, root):
    root = root.resolve()
    cwd = None
    inputs, outputs = set(), set()
    if path.stat().st_size > deps.MAX_BYTES:
        raise ValueError("Recorder trace too large")
    for line in path.read_text().splitlines():
        kind, sep, value = line.partition(" ")
        if not sep or not value:
            raise ValueError("Malformed recorder record")
        if kind == "PWD":
            p = Path(value)
            if not p.is_absolute() or p.resolve() != root or cwd is not None:
                raise ValueError("Recorder must have exactly one matching PWD")
            cwd = p
        elif kind in ("INPUT", "OUTPUT"):
            if cwd is None:
                raise ValueError("Recorder input before PWD")
            p = resolve_path(cwd, value)
            (inputs if kind == "INPUT" else outputs).add(p)
        else:
            raise ValueError(f"Unsupported recorder record: {kind}")
    if cwd is None or not inputs:
        raise ValueError("Empty recorder input set")
    # Read-after-write is an ambiguous dependency on generated state.
    if inputs & outputs:
        raise ValueError("Recorder reads and writes the same path")
    return inputs, outputs


def hash_file(path):
    if not path.is_file():
        raise ValueError(f"Missing recorder input: {path}")
    return deps.digest(path.parent.resolve(), path.name)


def audit(root, manifest, trace, phase, boxes, generated, external_roots):
    root = root.resolve()
    graph, order = deps.normalize(manifest)
    if phase == "dump":
        if boxes:
            raise ValueError("Initial dump audit must cover all boxes")
        names = order
    elif phase == "update":
        if not boxes or len(set(boxes)) != len(boxes) or not set(boxes) <= graph["boxes"].keys():
            raise ValueError("Unknown, duplicate or empty update box set")
        names = [name for name in order if name in boxes]
    else:
        raise ValueError("Unknown recorder phase")
    declared = set(graph["shared"])
    for name in names:
        row = graph["boxes"][name]
        declared.update([row["source"], *row["inputs"]])
    generated = set(deps.unique_list(generated, deps.file_name))
    all_declared = set(graph["shared"])
    for row in graph["boxes"].values():
        all_declared.update([row["source"], *row["inputs"]])
    if generated & all_declared:
        raise ValueError("Generated inputs must not exempt declared dependencies")
    inputs, outputs = parse_recorder(trace, root)
    local, external, artifacts, undeclared = {}, {}, {}, []
    roots = [p.resolve() for p in external_roots]
    if any(not p.is_dir() or p == Path(p.anchor) or root.is_relative_to(p)
           for p in roots):
        raise ValueError("External roots must be narrow, existing and separate from the workload")
    for path in sorted(inputs):
        value = hash_file(path)
        if path.is_relative_to(root):
            relative = path.relative_to(root).as_posix()
            if relative in generated:
                artifacts[relative] = value
            elif relative in declared:
                local[relative] = value
            else:
                undeclared.append(relative)
        elif any(path.is_relative_to(p) for p in roots):
            external[str(path)] = value
        else:
            undeclared.append(str(path))
    if undeclared:
        raise ValueError("Undeclared recorder inputs: " + ", ".join(undeclared))
    if artifacts.keys() != generated:
        raise ValueError("Expected generated input absent from recorder")
    # An output outside the disposable stage is never allowed.
    if any(not p.is_relative_to(root) for p in outputs):
        raise ValueError("Recorder output outside workload")
    if phase == "update" and not any(p.endswith(".fmt") for p in artifacts):
        raise ValueError("Update trace must record its input format")
    return {"version": 1, "phase": phase, "boxes": names,
            "context_sha256": graph["context_sha256"],
            "local": local, "external": external, "generated": artifacts,
            "trace_sha256": hash_file(trace.resolve()),
            "outputs": sorted(p.relative_to(root).as_posix() for p in outputs)}


def merge_external(previous, current):
    """Retain previously observed inputs; a changed shared file forces rebuild."""
    result = dict(previous)
    for name, value in current.items():
        if name in result and result[name] != value:
            raise ValueError(f"Previously recorded external input changed: {name}")
        result[name] = value
    return result


def verify_external(observed):
    if not isinstance(observed, dict):
        raise ValueError("Invalid external observations")
    for name, expected in observed.items():
        path = Path(name)
        if not path.is_absolute() or not isinstance(expected, str) or not deps.SHA.fullmatch(expected):
            raise ValueError("Invalid external input fingerprint")
        if resolve_path(path.parent, path.name) != path or hash_file(path) != expected:
            raise ValueError(f"Previously recorded external input changed: {name}")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--root", type=Path, required=True)
    parser.add_argument("--manifest", type=Path, required=True)
    parser.add_argument("--trace", type=Path, required=True)
    parser.add_argument("--phase", choices=["dump", "update"], required=True)
    parser.add_argument("--box", action="append", default=[])
    parser.add_argument("--generated", action="append", default=[])
    parser.add_argument("--external-root", type=Path, action="append", default=[])
    parser.add_argument("--prior", type=Path, help="Prior audit required for update")
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    if args.phase == "update" and not args.prior:
        parser.error("Update requires an earlier audit")
    if args.phase == "dump" and args.prior:
        parser.error("A fresh dump must not inherit previous observations")
    result = audit(args.root, deps.read_json(args.manifest), args.trace, args.phase,
                   args.box, args.generated, args.external_root)
    if args.prior:
        prior = deps.read_json(args.prior)
        if (prior["version"] != 1 or prior["phase"] not in ("dump", "update") or
                prior["context_sha256"] != result["context_sha256"]):
            raise ValueError("Prior audit context mismatch")
        verify_external(prior["external"])
        result["external"] = merge_external(prior["external"], result["external"])
    with args.output.open("x") as stream:
        json.dump(result, stream, indent=2, sort_keys=True)
        stream.write("\n")
    print(f"PASS: {len(result['local'])} local, {len(result['external'])} retained external inputs")
    return 0


if __name__ == "__main__":
    try:
        sys.exit(main())
    except (OSError, ValueError, TypeError, KeyError) as error:
        print(f"Recorder audit unavailable: {error}", file=sys.stderr)
        sys.exit(1)
