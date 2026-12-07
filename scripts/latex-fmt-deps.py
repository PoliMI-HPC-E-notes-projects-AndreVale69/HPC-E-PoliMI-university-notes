#!/usr/bin/env python3
"""Track the real inputs read while dumping a pdfTeX precompiled preamble."""
import hashlib
import json
import os
import platform
import subprocess
from pathlib import Path
import sys

def capture(main, fls, out, generated_loader=None):
    cwd = Path.cwd().resolve()
    root = Path(main).resolve()
    generated_loader = Path(generated_loader).resolve() if generated_loader else None
    entries = set()
    lines = Path(fls).read_text(errors="surrogateescape").splitlines()
    def resolve(name):
        p = Path(name)
        return (p if p.is_absolute() else cwd / p).resolve()
    inputs = {resolve(line[6:]) for line in lines if line.startswith("INPUT ")}
    # ifplatform v0.4a uses uname -s > <jobname>.w18, reads the result,
    # then deletes it. Accept ONLY that exact missing path when the
    # recorded package implements the recognized probe. No generic
    # exemption for missing inputs or other .w18 files.
    probe = cwd / (root.stem + ".w18")
    providers = [p for p in inputs if p.name == "ifplatform.sty" and p.is_file()]
    known_probe = False
    if len(providers) == 1 and platform.system() == "Linux":
        code = providers[0].read_bytes()
        known_probe = all(token in code for token in (
            rb"\edef\ip@file{\jobname.w18}",
            rb'\ShellEscape{uname -s > "\ip@file"}',
            rb"\CatchFileDef\@tempa{\ip@file}{}",
            rb'\ShellEscape{rm -- "\ip@file"}',
        ))
    for p in inputs:
        if p == generated_loader:
            continue  # Generated loader is derived from separately keyed sources.
        if p == root:
            continue  # The root preamble is hashed separately, not its body.
        if not p.is_file():
            if p == probe and known_probe:
                entries.add(("platform-probe", str(providers[0])))
                continue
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
        if mode == "platform-probe":
            # The probe result and provider contents, not a deleted file,
            # are the actual dependencies. Re-run the same host command.
            try:
                feed((mode, name, platform.system(),
                      subprocess.check_output(["uname", "-s"]).strip().decode("ascii"),
                      hashlib.file_digest(path.open("rb"), "sha256").hexdigest()))
            except (OSError, subprocess.SubprocessError, UnicodeError):
                feed((mode, name, "probe unavailable"))
            continue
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
