#!/usr/bin/env python3
"""Track the real inputs read while dumping a pdfTeX precompiled preamble."""
import hashlib
import json
import os
from pathlib import Path
import sys

def capture(main, fls, out, generated_loader=None):
    cwd = Path.cwd().resolve()
    root = Path(main).resolve()
    generated_loader = Path(generated_loader).resolve() if generated_loader else None
    entries = set()
    for line in Path(fls).read_text(errors="surrogateescape").splitlines():
        if not line.startswith("INPUT "):
            continue
        p = Path(line[6:])
        if not p.is_absolute():
            p = cwd / p
        p = p.resolve()
        if p == generated_loader:
            continue  # Generated loader is derived from separately keyed sources.
        if p == root:
            continue  # The root preamble is hashed separately, not its body.
        if not p.is_file():
            raise ValueError(f"Recorded dependency is missing: {p}")
        if p.is_relative_to(cwd):
            entries.add(("local", p.relative_to(cwd).as_posix()))
        else:
            entries.add(("external", str(p)))
    if not entries:
        raise ValueError("No recorded format dependencies")
    Path(out).write_text(json.dumps(sorted(entries), separators=(",", ":"))+"\n")

def fingerprint(manifest):
    p = Path(manifest)
    if not p.is_file():
        print("no-format-dependency-manifest-v1")
        return
    h = hashlib.sha256()
    def feed(item):
        h.update(json.dumps(item, separators=(",", ":"), ensure_ascii=True).encode("ascii"))
        h.update(b"\n")
    feed("format-dependency-manifest-v1")
    for mode, name in json.loads(p.read_text()):
        path = Path(name)
        try:
            st = path.stat()
            if mode == "local":
                # Content hash for local inputs; relative paths survive preview/staging copies.
                feed((mode, name, hashlib.file_digest(path.open("rb"), "sha256").hexdigest()))
            elif mode == "external":
                # Fast metadata check for package/font files and TeX configuration.
                feed((mode, name, st.st_size, st.st_mtime_ns))
            else:
                raise ValueError("Unknown dependency scope")
        except FileNotFoundError:
            feed((mode, name, "missing"))
    for name in ("TEXINPUTS", "TEXMFCNF", "TEXMFHOME", "TEXMFLOCAL",
                 "TEXMFSYSVAR", "TEXMFSYSCONFIG", "TEXMFVAR", "TEXMFCONFIG"):
        feed((name, os.environ.get(name, "")))
    print(h.hexdigest())

if __name__ == "__main__":
    if len(sys.argv) in (5,6) and sys.argv[1]=="capture":
        capture(*sys.argv[2:])
    elif len(sys.argv)==3 and sys.argv[1]=="fingerprint":
        fingerprint(sys.argv[2])
    else:
        raise SystemExit("usage: latex-fmt-deps.py capture main.tex input.fls output.json [generated-loader] | fingerprint manifest.json")
