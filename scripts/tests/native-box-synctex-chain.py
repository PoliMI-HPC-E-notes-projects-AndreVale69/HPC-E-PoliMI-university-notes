#!/usr/bin/env python3
"""Exercise native tag retention over repeated redumps of a two-box format.

A research gate: every figure line and sampled reference inverse position
must match ordinary rendering. Retain reports even on a navigation mismatch.
"""
import argparse
from collections import Counter
import importlib.util
import json
import os
import shutil
from pathlib import Path
import subprocess as sp
import sys

SCRIPTS = Path(__file__).resolve().parents[1]


def load(name, path):
    spec = importlib.util.spec_from_file_location(name, path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


fixture = load("fixture", SCRIPTS / "tests/native-box-format-smoke.py")
sync = load("sync", SCRIPTS / "synctex-check.py")
fastdump = load("fastdump", SCRIPTS / "latex-fastdump.py")
store = load("store", SCRIPTS / "pdftex-box-store.py")
NAMES = ("hpcBoxA", "hpcBoxB")
CIRCUITS = (
    r"\begin{quantikz}" + "\n" + r"\lstick{$\ket{0}$} & \gate{H} & \qw" + "\n" + r"\end{quantikz}",
    r"\begin{quantikz}" + "\n" + r"\lstick{$\ket{0}$} & \ctrl{1} & \qw \\" + "\n" +
    r"\lstick{$\ket{1}$} & \targ{} & \qw" + "\n" + r"\end{quantikz}",
)


def exercise(root, engine, transactional=False, inputs=None, surrounding=False):
    env = fastdump.tex_environment()
    env.update(SOURCE_DATE_EPOCH="1780000000", FORCE_SOURCE_DATE="1", LC_ALL="C", TZ="UTC")
    for key in ("HPC_SYNCTEX_IMPORT", "HPC_SYNCTEX_EXPORT"):
        env.pop(key, None)
    stock, cached = root / "stock", root / "cached"
    stock.mkdir()
    cached.mkdir()
    common = ("-no-mktex=fmt", "-no-shell-escape", "-synctex=-1", "-halt-on-error",
              "-interaction=nonstopmode")

    def run(directory, *cmd, extra=None):
        p = sp.run(cmd, cwd=directory, env={**env, **(extra or {})},
                   stdout=sp.PIPE, stderr=sp.PIPE, timeout=120)
        if p.returncode:
            raise RuntimeError(f"{cmd}: {p.stdout[-2000:]!r} {p.stderr[-2000:]!r}")
        return p.stdout

    def write(directory, name, content):
        (directory / name).write_text(content, encoding="utf-8")

    def source(i):
        return r"\input{circuit" + str(i) + ".tex}"

    def unbox(name):
        return r"\leavevmode\unhcopy" + chr(92) + name + "{}"

    circuits = [p.read_text().strip() for p in inputs] if inputs else list(CIRCUITS)
    second_old, second_new = (r"\gate{A}", r"\gate{X}") if inputs else (r"\ket{1}", r"\ket{0}")
    if circuits[0].count(r"\gate{H}") != 1 or circuits[1].count(second_old) != 1:
        raise ValueError("Selected circuit snippets do not contain unique edit targets")
    stock_body = fixture.body([source(0), source(1)])
    cached_body = fixture.body([unbox(n) for n in NAMES])
    stock_definitions = cached_definitions = ""
    if surrounding:
        aliases = ("hpcRenderA", "hpcRenderB")
        for directory in (stock, cached):
            write(directory, "body.tex", "A paragraph before the circuits.\n\\par\n" +
                  "".join("Before " + chr(92) + a + " after.\\par\n" for a in aliases) +
                  "A paragraph after the circuits.\n")
        stock_definitions = "".join(r"\newcommand{" + chr(92) + a + "}{" + source(i) + "}\n"
                                    for i,a in enumerate(aliases))
        cached_definitions = "".join(r"\newcommand{" + chr(92) + a + "}{" + unbox(n) + "}\n"
                                     for a,n in zip(aliases,NAMES))
        stock_body = cached_body = "\\begin{document}\n\\input{body.tex}\n\\end{document}\n"
    write(stock, "main.tex", fixture.PREAMBLE + stock_definitions + stock_body)
    write(cached, "main.tex", fixture.PREAMBLE +
          "".join(fixture.definition(name, source(i), True) for i, name in enumerate(NAMES)) +
          cached_definitions + "\\csname endofdump\\endcsname\n" + cached_body)
    installed = run(cached, "kpsewhich", "mylatexformat.ltx").decode().strip()
    run(cached, sys.executable, str(SCRIPTS / "latex-preamble.py"), "adapter", installed, "loader.ltx")
    loader = cached / "loader.ltx"
    original = loader.read_bytes()
    if original.count(fixture.HOOK) != 1:
        raise ValueError("Unrecognized dump hook")
    loader.write_bytes(original.replace(fixture.HOOK, fixture.STARTUP + fixture.HOOK, 1))
    report = {"version": 1, "engine": str(engine), "transactional": transactional, "steps": []}
    cache = store.Store(root / "cache") if transactional else None
    generation = None
    texroot = Path(run(cached, "kpsewhich", "-var-value=TEXMFROOT").decode().strip()).resolve()
    context = store.sha(store.encode({"engine":store.file_hash(engine),
                                     "loader":store.file_hash(loader),
                                     "source_date":env["SOURCE_DATE_EPOCH"], "texroot":str(texroot)}))
    manifest = {"version":1,"context_sha256":context,"shared":["main.tex", *(["body.tex"] if surrounding else [])],
                "boxes":{name:{"source":f"circuit{i}.tex","inputs":[],"depends_on":[]}
                         for i,name in enumerate(NAMES)}}

    for step, edit in enumerate((None, 0, 1, 0)):
        if edit == 0:
            circuits[0] = circuits[0].replace(r"\gate{H}", r"\gate{X}") if step == 1 else circuits[0].replace(r"\gate{X}", r"\gate{Z}")
        elif edit == 1:
            circuits[1] = circuits[1].replace(second_old, second_new)
        for directory in (stock, cached):
            for i, text in enumerate(circuits):
                write(directory, f"circuit{i}.tex", text + "%\n")
        before = store.deps.snapshot(cached, manifest) if cache else None
        parent_tags = None
        if cache and step:
            planned = cache.inspect(cached, manifest, engine)
            if planned["action"] != "update" or planned["boxes"] != [NAMES[edit]]:
                raise ValueError(f"Unexpected update plan: {planned}")
            parent_tags = store.file_hash(Path(planned["tags"]))
        tags = cached / f"step-{step}.tags"
        extra = {"HPC_SYNCTEX_EXPORT": str(tags)}
        if not step:
            run(cached, str(engine), "-ini", "-recorder", *common, "-jobname=base",
                "&pdflatex", "loader.ltx", "main.tex", extra=extra)
            fmt = cached / "base.fmt"
            if cache:
                audit = store.recorder.audit(cached, manifest, cached/"base.fls", "dump",
                                             [], ["loader.ltx"], [texroot])
        else:
            extra["HPC_SYNCTEX_IMPORT"] = str(cached / f"step-{step-1}.tags")
            # Use a distinct input format filename for the redump, so the
            # old format is never overwritten while it is being loaded.
            parent = cached / f"parent-{step}.fmt"
            if cache:
                shutil.copyfile(planned["format"], parent)
                extra["HPC_SYNCTEX_IMPORT"] = planned["tags"]
            else:
                fmt.rename(parent)
            write(cached, "update.tex", fixture.definition(NAMES[edit], source(edit)) + "\\dump\n")
            run(cached, str(engine), "-ini", "-recorder", *common, "-jobname="+fixture.UPDATE_JOB,
                "&"+parent.stem, "update.tex", extra=extra)
            fmt = cached / (fixture.UPDATE_JOB + ".fmt")
            if cache:
                audit = store.recorder.audit(cached, manifest, cached/(fixture.UPDATE_JOB+".fls"),
                                             "update", [NAMES[edit]], [parent.name,"update.tex"], [texroot])
                audit["external"] = store.recorder.merge_external(
                    cache.read(generation)[2]["external"], audit["external"])
        run(stock, "pdflatex", *common, "main.tex")
        run(cached, str(engine), *common, "-fmt="+fmt.stem, "main.tex",
            extra={"HPC_SYNCTEX_IMPORT": str(tags)})
        text = [run(d, "pdftotext", "-layout", "main.pdf", "-") for d in (stock, cached)]
        raster = [run(d, "pdftoppm", "-r", "120", "main.pdf") for d in (stock, cached)]
        row = {"step": step, "edited_box": edit, "text_exact": text[0] == text[1],
               "raster_exact": raster[0] == raster[1], "tag_count": len(tags.read_text().splitlines()),
               "forward": [], "reverse": []}
        coordinates = set()
        for name in [*(f"circuit{i}.tex" for i in range(len(NAMES))),
                     *(["body.tex"] if surrounding else [])]:
            for line in sync.source_lines(stock / name, False):
                req = ["view", "-i", f"{line}:1:{name}", "-o", "main.pdf"]
                a,b = [sync.query(d, req, sync.FORWARD) for d in (stock,cached)]
                coordinates.update((v[0],v[1],v[2]) for v in a)
                row["forward"].append({"file": name, "line": line, "exact": a == b,
                                       "stock": len(a), "cached": len(b),
                                       "matching": sum((Counter(a)&Counter(b)).values())})
        for page,x,y in sorted(coordinates):
            req = ["edit", "-o", f"{page}:{x}:{y}:main.pdf"]
            a,b = [sync.query(d, req, sync.REVERSE) for d in (stock,cached)]
            row["reverse"].append({"page": page, "x": x, "y": y, "exact": a == b})
        row["navigation_exact"] = bool(coordinates) and all(x["exact"] for x in row["forward"]+row["reverse"])
        row["checkpoints_exact"] = (stock/"main.aux").read_bytes() == (cached/"main.aux").read_bytes()
        if cache:
            if not all(row[k] for k in ("navigation_exact","text_exact","raster_exact","checkpoints_exact")):
                print("Validation failed; generation not published", flush=True)
            elif store.deps.snapshot(cached, manifest) != before:
                raise ValueError("Inputs changed during build")
            else:
                bundle = root/f"generation-{step}"
                bundle.mkdir()
                state, receipt, audit_path = (bundle/n for n in ("snapshot.json","validation.json","audit.json"))
                state.write_bytes(store.encode(before))
                audit_path.write_bytes(store.encode(audit))
                pages = int(next(line.split(":",1)[1] for line in
                            run(stock,"pdfinfo","main.pdf").decode().splitlines() if line.startswith("Pages:")))
                receipt.write_bytes(store.encode({"version":2,
                    "format_sha256":store.file_hash(fmt),"snapshot_sha256":store.file_hash(state),
                    "audit_sha256":store.file_hash(audit_path),"engine_sha256":store.file_hash(engine),
                    "dpi":120,"pages":pages,"raster_exact":True,"text_exact":True,
                    "checkpoints_exact":True,"tags_sha256":store.file_hash(tags),
                    "parent_tags_sha256":parent_tags,"navigation_exact":True,
                    "forward_queries":sum(r["stock"]>0 for r in row["forward"]),
                    "reverse_queries":len(row["reverse"])}))
                previous = generation
                generation = cache.publish(previous,fmt,state,audit_path,receipt,engine,tags=tags)
                if cache.inspect(cached,manifest,engine)["action"]!="reuse":
                    raise ValueError("Published generation is not reusable")
                if previous:
                    cache.read(previous)
                row["generation"] = generation
        report["steps"].append(row)
        (root / "report.json").write_text(json.dumps(report,indent=2)+"\n")
        print("step",step,"tags",row["tag_count"],"text/raster",row["text_exact"],row["raster_exact"],
              "forward",sum(x["exact"] for x in row["forward"]),"/",len(row["forward"]),
              "reverse",sum(x["exact"] for x in row["reverse"]),"/",len(row["reverse"]),flush=True)
        if not (row["text_exact"] and row["raster_exact"]) or (cache and "generation" not in row):
            return 1
    return int(not all(r["navigation_exact"] for r in report["steps"]))


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--engine", type=Path, required=True)
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--circuits", nargs=2, type=Path, help="Two trusted snippets with unique H and A gates")
    parser.add_argument("--surrounding", action="store_true", help="Include identical surrounding body source in navigation checks")
    parser.add_argument("--transactional", action="store_true", help="Publish each validated format and tag generation")
    args = parser.parse_args()
    root, engine = args.output.resolve(), args.engine.resolve()
    if root.exists() or root.is_relative_to(SCRIPTS.parent):
        parser.error("Use a new diagnostic directory outside the repository")
    if not engine.is_file() or not os.access(engine, os.X_OK):
        parser.error("Expected executable experimental engine")
    root.mkdir(parents=True)
    return exercise(root, engine, args.transactional, args.circuits, args.surrounding)


if __name__ == "__main__":
    sys.exit(main())
