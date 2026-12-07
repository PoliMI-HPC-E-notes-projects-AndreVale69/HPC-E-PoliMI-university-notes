#!/usr/bin/env python3
"""Isolated section-local TikZ workers. Never modify the original document."""
import json
import os
from pathlib import Path
import re
import shlex
import shutil
import subprocess
import sys
import tempfile

CONTEXT = ".latex-section-workers"
TARGET = re.compile(r"tikz-cache/[A-Za-z0-9_.-]+")
INCLUDE = re.compile(r"(?m)^[ \t]*\\include\{([^}]+)\}")
NAMED = re.compile(r"(?m)^[ \t]*\\tikzsetnextfilename\{([^}]+)\}")

def prepare(stem):
    stage = Path.cwd()
    main = (stage / (stem + ".tex")).read_text()
    worker = (stage / "latex-worker-generated.tex").read_text()
    if worker.count(r"\begin{document}") != 1:
        raise ValueError("Unsupported document boundary")
    includes = set(INCLUDE.findall(main))
    mapping = {}
    def scan(p, sec, seen):
        p = p.resolve()
        if p in seen or not p.is_relative_to(stage) or not p.is_file():
            raise ValueError("Unsupported recursive input: " + str(p))
        seen = seen | {p}
        data = p.read_text()
        for name in NAMED.findall(data):
            target = "tikz-cache/" + name
            if not TARGET.fullmatch(target) or target in mapping:
                raise ValueError("Unsupported or ambiguous named figure: " + target)
            mapping[target] = sec
        # Resolve literal local inputs, including external .tikz source files.
        for rel in re.findall(r"(?m)^[ \t]*\\input\{([^}]+)\}", data):
            if not re.fullmatch(r"[A-Za-z0-9_./-]+", rel):
                continue
            q = stage / rel
            if not q.is_file():
                q = stage / (rel + ".tex")
            if q.is_file():
                scan(q, sec, seen)
    for sec in sorted(includes):
        p = stage / (sec + ".tex")
        if p.is_file():
            scan(p, sec, set())
    targets = (stage / (stem + ".figlist")).read_text().splitlines()
    if not targets or not set(targets).issubset(mapping):
        raise ValueError("Cannot map every external figure to a direct include")
    mf = (stage / "latex-worker-generated.makefile").read_text()
    pattern = re.compile(r'(?m)^\tpdflatex -fmt=latex-worker-generated .*?-jobname "([^"]+)" latex-worker-generated\.tex$')
    helper = Path(__file__).resolve().as_posix()
    if "$" in helper or "\n" in helper:
        raise ValueError("Unsupported helper path")
    def command(m):
        target = m[1]
        if target not in targets:
            raise ValueError("Unexpected target")
        return "\tpython3 " + shlex.quote(helper) + " run " + shlex.quote(target)
    mf, count = pattern.subn(command, mf)
    if count != len(targets):
        raise ValueError("Unexpected generated Makefile commands")
    ctx = stage / CONTEXT
    ctx.mkdir()
    snapshot = ctx / "snapshot"
    snapshot.mkdir()
    # Workers read the same immutable aux and resource snapshot. Their temporary
    # directories are siblings of the stage to preserve relative input paths.
    subprocess.run(["rsync", "-a", "--exclude=/" + CONTEXT + "/",
                    "--exclude=/latex-worker-generated-cache/",
                    "--exclude=/*.log", "--exclude=/" + stem + ".pdf",
                    str(stage) + "/", str(snapshot) + "/"], check=True)
    (ctx / "mapping.json").write_text(json.dumps({t:mapping[t] for t in targets}))
    (ctx / "workers.makefile").write_text(mf)
    print("TikZ: isolated section-local workers prepared", flush=True)

def run(target):
    stage = Path.cwd()
    ctx = stage / CONTEXT
    mapping = json.loads((ctx / "mapping.json").read_text())
    if not TARGET.fullmatch(target) or target not in mapping:
        raise ValueError("Invalid worker target")
    name = Path(target).name
    # Unique directory, with no shared TeX aux/output writes.
    with tempfile.TemporaryDirectory(prefix=stage.name + ".worker-", dir=stage.parent) as tmp:
        work = Path(tmp)
        subprocess.run(["rsync", "-a", str(ctx / "snapshot") + "/", str(work) + "/"], check=True)
        p = work / "latex-worker-generated.tex"
        s = p.read_text()
        p.write_text(s.replace(r"\begin{document}", r"\includeonly{" + mapping[target] + "}\n" + r"\begin{document}", 1))
        proc = subprocess.run(["pdflatex", "-fmt=latex-worker-generated", "-shell-escape",
                               "-halt-on-error", "-interaction=nonstopmode", "-file-line-error",
                               "-jobname=" + target, p.name], cwd=work,
                              stdout=subprocess.PIPE, stderr=subprocess.STDOUT)
        output = work / (target + ".pdf")
        if proc.returncode or not output.is_file() or output.stat().st_size == 0:
            (stage / "tikz-cache" / (name + ".section-error.log")).write_bytes(proc.stdout)
            print(proc.stdout.decode(errors="replace")[-3000:], file=sys.stderr)
            raise SystemExit(proc.returncode or 1)
        # Each worker publishes only its own artifacts. Discovery owns md5 hashes.
        for ext in (".pdf", ".dpth", ".dep"):
            source = work / (target + ext)
            if source.is_file():
                dest = stage / (target + ext)
                temporary = stage / (target + ext + ".worker-tmp")
                shutil.copyfile(source, temporary)
                os.replace(temporary, dest)
        print("TikZ: isolated worker completed " + target, flush=True)

if __name__ == "__main__":
    if len(sys.argv) != 3:
        raise SystemExit("usage: latex-section-worker.py prepare stem | run target")
    if sys.argv[1] == "prepare":
        prepare(sys.argv[2])
    elif sys.argv[1] == "run":
        run(sys.argv[2])
    else:
        raise SystemExit("unknown mode")
