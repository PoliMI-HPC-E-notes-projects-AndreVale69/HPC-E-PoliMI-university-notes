#!/usr/bin/env python3
"""Transactional local store for explicitly validated native-box formats.

Trusted caller supplies the dependency snapshot, recorder audit and a
validation receipt bound to exact bytes. This is not a production renderer.
"""
import argparse
import contextlib
import fcntl
import gzip
import hashlib
import importlib.util
import json
import os
from pathlib import Path
import shutil
import sys
import tempfile

SCRIPTS = Path(__file__).resolve().parent
spec = importlib.util.spec_from_file_location("recorder", SCRIPTS / "pdftex-box-recorder.py")
recorder = importlib.util.module_from_spec(spec)
spec.loader.exec_module(recorder)
deps = recorder.deps
FILES = ("format.fmt", "snapshot.json", "audit.json", "validation.json")
TAGGED_FILES = (*FILES, "synctex.tags")
# Reserve headroom below the native engine's 100,000-tag import/export limit.
TAG_REBUILD_THRESHOLD = 90000


def tag_table(path):
    # Bound input size and match the native engine's sequential tag protocol.
    if path.stat().st_size > 64 * 1024 * 1024:
        raise ValueError("SyncTeX tag table too large")
    data = regular(path).read_bytes()
    if not data or not data.endswith(b"\n"):
        raise ValueError("Empty or unterminated SyncTeX tag table")
    rows = data[:-1].split(b"\n")
    if len(rows) > 100000:
        raise ValueError("SyncTeX tag namespace exhausted")
    for number, row in enumerate(rows, 1):
        tag, sep, name = row.partition(b"\t")
        if (not sep or tag != str(number).encode() or not name or len(name) > 8000
                or any(c in name for c in (b"\r", b"\t", b"\0"))):
            raise ValueError("Malformed SyncTeX tag table")
    return rows



def encode(value):
    return (json.dumps(value, sort_keys=True, separators=(",", ":"), ensure_ascii=True) + "\n").encode()


def sha(data):
    return hashlib.sha256(data).hexdigest()


def regular(path):
    if path.is_symlink() or not path.is_file():
        raise ValueError(f"Missing or nonregular artifact: {path}")
    return path


def file_hash(path):
    return recorder.hash_file(regular(path))


def sync_dir(path):
    fd = os.open(path, os.O_RDONLY | os.O_DIRECTORY)
    try:
        os.fsync(fd)
    finally:
        os.close(fd)


def write_file(path, data):
    with path.open("xb") as stream:
        stream.write(data)
        stream.flush()
        os.fsync(stream.fileno())


def validate_receipt(receipt, hashes, engine):
    expected = {"version", "format_sha256", "snapshot_sha256", "audit_sha256",
                "engine_sha256", "dpi", "pages", "raster_exact", "text_exact",
                "checkpoints_exact"}
    tagged = "synctex.tags" in hashes
    if tagged:
        expected.update(("tags_sha256", "parent_tags_sha256", "navigation_exact",
                         "forward_queries", "reverse_queries"))
    if (not isinstance(receipt, dict) or set(receipt) != expected or
            receipt["version"] != (2 if tagged else 1)):
        raise ValueError("Invalid validation receipt")
    for field, name in (("format_sha256", "format.fmt"),
                        ("snapshot_sha256", "snapshot.json"), ("audit_sha256", "audit.json")):
        if receipt[field] != hashes[name]:
            raise ValueError(f"Validation receipt does not bind {name}")
    if tagged:
        if receipt["tags_sha256"] != hashes["synctex.tags"]:
            raise ValueError("Validation receipt does not bind SyncTeX tags")
        parent = receipt["parent_tags_sha256"]
        if parent is not None and (not isinstance(parent, str) or not deps.SHA.fullmatch(parent)):
            raise ValueError("Invalid parent tag fingerprint")
        if (receipt["navigation_exact"] is not True or
                any(type(receipt[k]) is not int or receipt[k] < 1
                    for k in ("forward_queries", "reverse_queries"))):
            raise ValueError("Validation receipt does not establish navigation equivalence")
    if receipt["engine_sha256"] != engine or not deps.SHA.fullmatch(engine):
        raise ValueError("Validation engine mismatch")
    if (type(receipt["dpi"]) is not int or receipt["dpi"] < 120 or
            type(receipt["pages"]) is not int or receipt["pages"] < 1 or
            any(receipt[k] is not True for k in ("raster_exact", "text_exact", "checkpoints_exact"))):
        raise ValueError("Validation receipt does not establish required equivalence")


def validate_audit(snapshot, audit):
    deps.validate_state(snapshot)
    if (not isinstance(audit, dict) or audit.get("version") != 1 or
            audit.get("phase") not in ("dump", "update") or
            audit.get("context_sha256") != snapshot["graph"]["context_sha256"]):
        raise ValueError("Audit and snapshot context mismatch")
    names = audit["boxes"]
    if not isinstance(names, list) or not names or len(set(names)) != len(names):
        raise ValueError("Invalid audited box set")
    if names != [n for n in snapshot["order"] if n in names]:
        raise ValueError("Unknown or unordered audited boxes")
    if audit["phase"] == "dump" and names != snapshot["order"]:
        raise ValueError("Initial dump audit must cover all boxes")
    allowed = set(snapshot["graph"]["shared"])
    for name in names:
        row = snapshot["graph"]["boxes"][name]
        allowed.update([row["source"], *row["inputs"]])
    if not isinstance(audit["local"], dict):
        raise ValueError("Invalid local input fingerprints")
    for name, value in audit["local"].items():
        if name not in allowed or snapshot["files"].get(name) != value:
            raise ValueError(f"Audit input disagrees with snapshot: {name}")
    for scope in ("external", "generated"):
        if not isinstance(audit[scope], dict) or not all(
                isinstance(v, str) and deps.SHA.fullmatch(v) for v in audit[scope].values()):
            raise ValueError(f"Invalid {scope} fingerprints")
    if not isinstance(audit.get("trace_sha256"), str) or not deps.SHA.fullmatch(audit["trace_sha256"]):
        raise ValueError("Missing trace fingerprint")


class Store:
    def __init__(self, path):
        if path.is_symlink():
            raise ValueError("Symlinked cache root")
        self.path = path.resolve()
        self.path.mkdir(parents=True, exist_ok=True)
        self.entries = self.path / "entries"
        if self.entries.is_symlink():
            raise ValueError("Symlinked entries directory")
        self.entries.mkdir(exist_ok=True)
        sync_dir(self.path)

    @contextlib.contextmanager
    def lock(self):
        fd = os.open(self.path / "lock", os.O_CREAT | os.O_RDWR | os.O_NOFOLLOW, 0o600)
        try:
            fcntl.flock(fd, fcntl.LOCK_EX)
            yield
        finally:
            os.close(fd)

    def current_id(self):
        pointer = self.path / "current"
        if not pointer.exists() and not pointer.is_symlink():
            return None
        value = regular(pointer).read_text().strip()
        if not deps.SHA.fullmatch(value):
            raise ValueError("Invalid current generation")
        return value

    def read(self, identity):
        if not isinstance(identity, str) or not deps.SHA.fullmatch(identity):
            raise ValueError("Invalid generation identity")
        entry = self.entries / identity
        if entry.is_symlink() or not entry.is_dir():
            raise ValueError("Missing generation directory")
        meta = deps.read_json(regular(entry / "entry.json"))
        if sha(encode(meta)) != identity or set(meta) != {"version", "parent", "engine_sha256", "files"}:
            raise ValueError("Generation metadata mismatch")
        if (meta["version"] not in (1, 2) or not isinstance(meta["files"], dict) or
                set(meta["files"]) != set(TAGGED_FILES if meta["version"] == 2 else FILES) or
                not all(isinstance(h, str) and deps.SHA.fullmatch(h)
                        for h in meta["files"].values()) or
                (meta["parent"] is not None and
                 (not isinstance(meta["parent"], str) or not deps.SHA.fullmatch(meta["parent"])))):
            raise ValueError("Invalid generation manifest")
        if any(file_hash(entry / name) != expected for name, expected in meta["files"].items()):
            raise ValueError("Generation artifact hash mismatch")
        snapshot = deps.read_json(entry / "snapshot.json")
        audit = deps.read_json(entry / "audit.json")
        receipt = deps.read_json(entry / "validation.json")
        validate_audit(snapshot, audit)
        validate_receipt(receipt, meta["files"], meta["engine_sha256"])
        if meta["version"] == 2:
            tag_table(entry / "synctex.tags")
        return meta, snapshot, audit

    def inspect(self, root, manifest, engine):
        identity = self.current_id()
        if identity is None:
            return {"action": "rebuild", "reason": "No current generation", "generation": None}
        meta, snapshot, audit = self.read(identity)
        current = deps.snapshot(root, manifest)
        if file_hash(engine) != meta["engine_sha256"]:
            return {"action": "rebuild", "reason": "Engine changed", "generation": identity}
        try:
            recorder.verify_external(audit["external"])
        except (OSError, ValueError):
            return {"action": "rebuild", "reason": "External dependency changed", "generation": identity}
        result = deps.plan(snapshot, current)
        if meta["version"] == 2 and result["action"] == "update" and len(
                tag_table(self.entries / identity / "synctex.tags")) >= TAG_REBUILD_THRESHOLD:
            return {"action": "rebuild", "reason": "SyncTeX tag history near engine limit",
                    "generation": identity, "boxes": current["order"]}
        result["generation"] = identity
        # The path is not a lease; entries are retained, never garbage-collected.
        if result["action"] in ("reuse", "update"):
            result["format"] = str(self.entries / identity / "format.fmt")
            if meta["version"] == 2:
                result["tags"] = str(self.entries / identity / "synctex.tags")
        return result

    def publish(self, expected, fmt, snapshot_path, audit_path, receipt_path, engine, *, tags=None):
        with self.lock():
            parent = self.current_id()
            if parent != expected:
                raise ValueError("Current generation changed; retry from a new snapshot")
            with tempfile.TemporaryDirectory(prefix=".staging-", dir=self.entries) as tmp:
                stage = Path(tmp)
                names = TAGGED_FILES if tags is not None else FILES
                sources = (fmt, snapshot_path, audit_path, receipt_path)
                if tags is not None:
                    sources += (tags,)
                for name, source in zip(names, sources):
                    before = file_hash(source)
                    with source.open("rb") as src, (stage / name).open("xb") as dst:
                        shutil.copyfileobj(src, dst)
                        dst.flush()
                        os.fsync(dst.fileno())
                    if file_hash(stage / name) != before or file_hash(source) != before:
                        raise ValueError("Artifact changed during publication")
                hashes = {name: file_hash(stage / name) for name in names}
                # Detect truncated gzip streams, not just a plausible header.
                with gzip.open(stage / "format.fmt", "rb") as stream:
                    if not stream.read(1):
                        raise ValueError("Empty format")
                    while stream.read(1024 * 1024):
                        pass
                snapshot = deps.read_json(stage / "snapshot.json")
                audit = deps.read_json(stage / "audit.json")
                receipt = deps.read_json(stage / "validation.json")
                engine_hash = file_hash(engine)
                validate_audit(snapshot, audit)
                validate_receipt(receipt, hashes, engine_hash)
                recorder.verify_external(audit["external"])
                if tags is not None:
                    new_tags = tag_table(stage / "synctex.tags")
                    if audit["phase"] == "dump" and receipt["parent_tags_sha256"] is not None:
                        raise ValueError("Fresh dump must not inherit a tag table")
                if audit["phase"] == "update":
                    if parent is None:
                        raise ValueError("Incremental publication requires a parent")
                    old, old_snapshot, old_audit = self.read(parent)
                    plan = deps.plan(old_snapshot, snapshot)
                    if plan["action"] != "update" or plan["boxes"] != audit["boxes"]:
                        raise ValueError("Incremental audit does not match planned edits")
                    if (old["version"] == 2) != (tags is not None):
                        raise ValueError("Changing tag protocol requires a fresh dump")
                    if tags is not None:
                        if receipt["parent_tags_sha256"] != old["files"]["synctex.tags"]:
                            raise ValueError("Redump did not import the exact parent tag table")
                        previous = tag_table(self.entries / parent / "synctex.tags")
                        if len(previous) >= TAG_REBUILD_THRESHOLD:
                            raise ValueError("SyncTeX tag history requires a fresh dump")
                        if new_tags[:len(previous)] != previous:
                            raise ValueError("Redump changed or discarded inherited tags")
                    if old["engine_sha256"] != engine_hash:
                        raise ValueError("Incremental update changed engine")
                    loaded = [v for k, v in audit["generated"].items() if k.endswith(".fmt")]
                    if loaded != [old["files"]["format.fmt"]]:
                        raise ValueError("Redump did not load the exact parent format")
                    if any(audit["external"].get(k) != v for k, v in old_audit["external"].items()):
                        raise ValueError("Redump dropped or changed retained dependencies")
                meta = {"version": 2 if tags is not None else 1, "parent": parent, "engine_sha256": engine_hash, "files": hashes}
                identity = sha(encode(meta))
                write_file(stage / "entry.json", encode(meta))
                sync_dir(stage)
                final = self.entries / identity
                if final.exists() or final.is_symlink():
                    self.read(identity)
                else:
                    # Same filesystem; readers never observe a partially filled entry.
                    os.rename(stage, final)
                    sync_dir(self.entries)
                # Atomic pointer commit is the only mutable publication state.
                fd, name = tempfile.mkstemp(prefix=".current-", dir=self.path)
                pointer = Path(name)
                try:
                    with os.fdopen(fd, "wb") as stream:
                        stream.write((identity + "\n").encode())
                        stream.flush()
                        os.fsync(stream.fileno())
                    os.replace(pointer, self.path / "current")
                    sync_dir(self.path)
                finally:
                    pointer.unlink(missing_ok=True)
                return identity


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--cache", type=Path, required=True)
    sub = parser.add_subparsers(dest="action", required=True)
    inspect = sub.add_parser("plan")
    for name in ("root", "manifest", "engine"):
        inspect.add_argument("--" + name, type=Path, required=True)
    publish = sub.add_parser("publish")
    publish.add_argument("--expected", required=True, help="Current generation SHA-256 or none")
    for name in ("format", "snapshot", "audit", "validation", "engine"):
        publish.add_argument("--" + name, type=Path, required=True)
    publish.add_argument("--tags", type=Path, help="Validated SyncTeX tag sidecar (version-2 receipt)")
    args = parser.parse_args()
    store = Store(args.cache)
    if args.action == "plan":
        print(json.dumps(store.inspect(args.root, deps.read_json(args.manifest), args.engine), indent=2))
    else:
        expected = None if args.expected == "none" else args.expected
        print(store.publish(expected, args.format, args.snapshot, args.audit, args.validation, args.engine, tags=args.tags))


if __name__ == "__main__":
    try:
        main()
    except (OSError, ValueError, TypeError, KeyError, EOFError) as error:
        print(json.dumps({"action": "ordinary", "reason": str(error)}))
        sys.exit(1)
