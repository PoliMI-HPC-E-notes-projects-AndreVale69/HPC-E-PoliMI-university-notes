#!/usr/bin/env python3
"""Experimental full-document isolation for named TikZ external workers."""
import json
import os
from pathlib import Path
import re
import shlex
import shutil
import subprocess as sp
import sys
import tempfile

CONTEXT = ".pdftex-isolated-workers"
STEM = re.compile(r"[A-Za-z0-9_-]+")
TARGET = re.compile(r"tikz-cache/[A-Za-z0-9_.-]+")


def command(stem, target):
    return ["pdflatex", "-shell-escape", "-halt-on-error",
            "-interaction=batchmode", "-jobname", target,
            r"\def\tikzexternalrealjob{" + stem + r"}\input{" + stem + "}"]


def rewrite(makefile, stem, targets, helper):
    expected = {}
    for target in targets:
        cmd = command(stem, target)
        recipe = " ".join(cmd[:-2]) + ' "' + cmd[-2] + '" "' + cmd[-1] + '"'
        expected["\t" + recipe] = target
    seen = set()
    lines = []
    for line in makefile.splitlines():
        if line.startswith("\tpdflatex"):
            target = expected.get(line)
            if target is None or target in seen:
                raise ValueError("Unsupported or duplicate TikZ worker recipe")
            seen.add(target)
            line = "\tpython3 " + shlex.quote(str(helper)) + " run " + shlex.quote(target)
        lines.append(line)
    if seen != set(targets):
        raise ValueError("Missing TikZ worker recipes")
    return "\n".join(lines) + "\n"


def prepare(stage, stem):
    if not STEM.fullmatch(stem):
        raise ValueError("Unsupported document stem")
    stage = stage.resolve()
    ctx = stage / CONTEXT
    if ctx.exists():
        raise ValueError("Existing isolated worker context")
    targets = (stage / (stem + ".figlist")).read_text().splitlines()
    if not targets or len(set(targets)) != len(targets) or not all(TARGET.fullmatch(t) for t in targets):
        raise ValueError("Unsupported or duplicate figure targets")
    # Cross-figure dependencies require a more general scheduler.
    if any((stage / (t + ".dep")).is_file() and (stage / (t + ".dep")).stat().st_size
           for t in targets):
        raise ValueError("Nonempty external figure dependencies require stock fallback")
    if any(path.is_symlink() for path in stage.rglob("*")):
        raise ValueError("Symlinked stage inputs require stock fallback")
    helper = Path(__file__).resolve()
    if any(c in str(helper) for c in "$\n\r"):
        raise ValueError("Unsupported helper path")
    mf = rewrite((stage / (stem + ".makefile")).read_text(), stem, targets, helper)
    ctx.mkdir()
    try:
        # Keep a single immutable snapshot of discovery state.
        sp.run(["rsync", "-a", "--exclude=/" + CONTEXT + "/",
                "--exclude=/*.log", "--exclude=/" + stem + ".pdf",
                str(stage) + "/", str(ctx / "snapshot") + "/"], check=True)
        (ctx / "manifest.json").write_text(json.dumps({"stem": stem, "targets": targets}))
        (ctx / "workers.makefile").write_text(mf)
    except BaseException:
        shutil.rmtree(ctx)
        raise
    print(f"TikZ: prepared {len(targets)} isolated full-document workers", flush=True)


def run(stage, target):
    stage = stage.resolve()
    ctx = stage / CONTEXT
    manifest = json.loads((ctx / "manifest.json").read_text())
    stem = manifest["stem"]
    if not STEM.fullmatch(stem) or not TARGET.fullmatch(target) or target not in manifest["targets"]:
        raise ValueError("Unknown worker target")
    name = Path(target).name
    # Keep private writes at the same relative depth as discovery.
    with tempfile.TemporaryDirectory(prefix=stage.name + ".full-worker-", dir=stage.parent) as tmp:
        work = Path(tmp)
        sp.run(["rsync", "-a", str(ctx / "snapshot") + "/", str(work) + "/"], check=True)
        for ext in (".pdf", ".dpth", ".log"):
            (work / (target + ext)).unlink(missing_ok=True)
        with (work / "worker.stdout").open("wb") as stream:
            proc = sp.run(command(stem, target), cwd=work, stdout=stream, stderr=sp.STDOUT)
        output = work / (target + ".pdf")
        if proc.returncode or not output.is_file() or not output.stat().st_size:
            error = stage / "tikz-cache" / (name + ".isolated-error.log")
            log = work / (target + ".log")
            shutil.copyfile(log if log.is_file() else work / "worker.stdout", error)
            raise RuntimeError(f"Worker failed: {target}; see {error}")
        dep = work / (target + ".dep")
        if dep.is_file() and dep.stat().st_size:
            raise RuntimeError(f"Worker declared unsupported dependencies: {target}")
        # Publish only this target; the discovery snapshot owns its md5.
        for ext in (".dpth", ".dep", ".pdf"):
            source = work / (target + ext)
            if source.is_file():
                os.replace(source, stage / (target + ext))
            elif ext != ".pdf":
                (stage / (target + ext)).unlink(missing_ok=True)
    print("TikZ: isolated full worker completed " + target, flush=True)


if __name__ == "__main__":
    try:
        if len(sys.argv) != 3 or sys.argv[1] not in ("prepare", "run"):
            raise ValueError("Usage: pdftex-isolated-workers.py prepare STEM | run TARGET")
        (prepare if sys.argv[1] == "prepare" else run)(Path.cwd(), sys.argv[2])
    except (OSError, ValueError, RuntimeError, sp.SubprocessError) as error:
        print(f"Isolated TikZ worker: {error}", file=sys.stderr)
        sys.exit(1)
