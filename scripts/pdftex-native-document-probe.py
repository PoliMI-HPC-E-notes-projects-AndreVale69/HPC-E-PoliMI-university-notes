#!/usr/bin/env python3
"""Warm full-document probe for one explicitly selected native Quantikz box.

A research experiment, not a renderer or a cache eligibility certificate.
The seed is a trusted converged document from an earlier validated benchmark.
Only private copies are transformed, preserving original file names and lines.
"""
import argparse
import hashlib
import importlib.util
import json
import os
from pathlib import Path
import re
import shutil
import signal
import subprocess as sp
import sys
import time

SCRIPTS = Path(__file__).resolve().parent


def load(name, path=None):
    spec = importlib.util.spec_from_file_location(name, path or SCRIPTS/(name+".py"))
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


bench = load("latex-benchmark")
sync = load("synctex-check")
inventory = load("pdftex-box-inventory")
fastdump = load("latex-fastdump")
fixture = load("fixture", SCRIPTS/"tests/native-box-format-smoke.py")


def transform(original, start, end):
    rows = original.splitlines(keepends=True)
    if not (1 <= start <= end <= len(rows)) or "\r" in original or not all(
            row.endswith("\n") for row in rows[start-1:end]):
        raise ValueError("Require complete LF-terminated selected source lines")
    selected = rows[start-1:end]
    if (not re.fullmatch(r"[ \t]*\\begin\{quantikz\}(?:\[[^\n]*\])?[ \t]*\n", selected[0])
            or not re.fullmatch(r"[ \t]*\\end\{quantikz\}[ \t]*\n", selected[-1])):
        raise ValueError("Require an entire standalone Quantikz environment")
    snippet = "".join(selected)
    # Preserve the source line number when the native box is constructed.
    padded = "%\n"*(start-1) + snippet.rstrip("\n") + "%\n"
    indent = selected[0][:len(selected[0])-len(selected[0].lstrip())]
    replay = indent + r"\leavevmode\unhcopy\HPCNativeProbeBox{}" + "\n"
    transformed = "".join(rows[:start-1]) + replay + "%\n"*(end-start) + "".join(rows[end:])
    assert len(transformed.splitlines()) == len(rows)
    return padded, transformed


def run(root, command, env, log, timeout):
    start = time.monotonic()
    with log.open("wb") as stream:
        process = sp.Popen(command, cwd=root, env=env, stdout=stream, stderr=sp.STDOUT,
                           start_new_session=True)
        try:
            rc = process.wait(timeout=timeout)
        except (sp.TimeoutExpired, KeyboardInterrupt):
            try:
                os.killpg(process.pid, signal.SIGKILL)
            except ProcessLookupError:
                pass
            process.wait()
            raise
    seconds = time.monotonic()-start
    if rc:
        raise RuntimeError(f"Command exited {rc}; see {log}")
    return seconds


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--document", required=True, help="Repository-relative main TeX source")
    parser.add_argument("--seed", type=Path, required=True)
    parser.add_argument("--source", required=True, help="Document-relative circuit source")
    parser.add_argument("--lines", required=True, help="Inclusive start:end lines")
    parser.add_argument("--engine", type=Path, required=True)
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--batch-helper", type=Path)
    parser.add_argument("--timeout", type=int, default=600)
    args = parser.parse_args()
    repo = SCRIPTS.parent
    doc = Path(args.document)
    source = Path(args.source)
    seed, out, engine = (p.resolve() for p in (args.seed, args.output, args.engine))
    if (doc.is_absolute() or source.is_absolute() or ".." in (*doc.parts,*source.parts)
            or not re.fullmatch(r"[A-Za-z0-9_./-]+",str(source))
            or out.exists() or out.is_relative_to(repo) or out.is_relative_to(seed)
            or seed.is_relative_to(out) or any(p.is_symlink() for p in seed.rglob("*"))):
        parser.error("Use safe relative sources, independent fresh output and non-symlink seed")
    if not engine.is_file() or not os.access(engine,os.X_OK):
        parser.error("Expected executable experimental engine")
    start,end=map(int,args.lines.split(":"))
    original=(repo/doc.parent/source).read_bytes().decode("utf-8")
    rows,issues=inventory.inspect(original,str(doc.parent/source))
    chosen=[r for r in rows if r["line_start"]==start and r["line_end"]==end
            and r["kind"]=="quantikz" and r["classification"]=="simple_candidate"
            and not r["name_hint"]]
    if issues or len(chosen)!=1:
        parser.error("Choose one explicitly reviewed lexical Quantikz candidate")
    padded, transformed = transform(original,start,end)
    out.mkdir(parents=True)
    inputs=out/"tracked"
    inputs.mkdir()
    source_hash=bench.tracked_copy(repo,doc,inputs)
    for p in inputs.rglob("*"):
        if p.is_file():
            other=seed/p.relative_to(inputs)
            if not other.is_file() or bench.sha(other)!=bench.sha(p):
                raise ValueError(f"Seed input mismatch: {p.relative_to(inputs)}")
    if not (seed/doc.with_suffix(".pdf").name).is_file():
        raise ValueError("Missing converged seed PDF")
    for mode in ("stock","cached"):
        shutil.copytree(seed,out/mode)
    stock,cached=out/"stock",out/"cached"
    main=cached/doc.name
    original_main=main.read_text()
    marker=r"\csname endofdump\endcsname"
    if original_main.count(marker)!=1:
        raise ValueError("Expected unique explicit format boundary")
    dump_main=original_main.replace(marker,fixture.definition("HPCNativeProbeBox",
                    r"\input{"+source.as_posix()+"}",True)+marker,1)
    (out/"dump-main.tex").write_text(dump_main)
    (out/"dump-circuit.tex").write_text(padded)
    (out/"replay-circuit.tex").write_text(transformed)
    report={"version":1,"kind":"native-full-document-research","document":str(doc),
            "source":str(source),"selection":chosen[0],"source_sha256":source_hash,
            "seed_pdf_sha256":bench.sha(seed/doc.with_suffix(".pdf").name),
            "engine_sha256":bench.sha(engine),"revision":sp.check_output(
                ["git","-C",str(repo),"rev-parse","HEAD"],text=True).strip(),
            "status":"incomplete","seconds":{}}
    def save():
        (out/"report.json").write_text(json.dumps(report,indent=2)+"\n")
    save()
    env=fastdump.tex_environment()
    env.update(SOURCE_DATE_EPOCH="1780000000",FORCE_SOURCE_DATE="1",LC_ALL="C",TZ="UTC")
    for key in ("HPC_SYNCTEX_IMPORT","HPC_SYNCTEX_EXPORT"):
        env.pop(key,None)
    common=["-no-mktex=fmt","-shell-escape","-synctex=-1","-halt-on-error","-interaction=nonstopmode"]
    fmt=cached/"native-probe.fmt"
    tags=cached/"native-probe.tags"
    try:
        # Keep the original root jobname and isolate dump output, since
        # preamble code may inspect the jobname or write auxiliary files.
        dumpdir=cached/"native-probe-dump"
        dumpdir.mkdir()
        loader=cached/"native-probe-loader.ltx"
        installed=sp.check_output(["kpsewhich","mylatexformat.ltx"],cwd=cached,env=env,text=True).strip()
        run(cached,[sys.executable,str(SCRIPTS/"latex-preamble.py"),"adapter",installed,str(loader)],
            env,out/"adapter.log",args.timeout)
        main.write_text(dump_main)
        (cached/source).write_text(padded)
        try:
            report["seconds"]["dump"]=run(cached,[str(engine),"-ini","-recorder",*common,
                    "-output-directory="+str(dumpdir),"-jobname="+doc.stem,
                    "&pdflatex",loader.name,doc.name],{**env,"HPC_SYNCTEX_EXPORT":str(tags)},
                    out/"dump.log",args.timeout)
            shutil.copyfile(dumpdir/(doc.stem+".fmt"),fmt)
        finally:
            main.write_text(original_main)
            (cached/source).write_text(transformed)
        report["format_bytes"]=fmt.stat().st_size
        report["tags_sha256"]=bench.sha(tags)
        report["seconds"]["stock"]=run(stock,["pdflatex",*common,doc.name],
                                          env,out/"stock.log",args.timeout)
        report["seconds"]["replay"]=run(cached,[str(engine),"-progname=pdflatex",
                        "-fmt="+fmt.stem,*common,doc.name],
                        {**env,"HPC_SYNCTEX_IMPORT":str(tags)},out/"replay.log",args.timeout)
        save()
        report["comparison"]=bench.compare(stock,cached,doc.stem,out,"native",120)
        save()
        overrides={str(source):{"stock_sha256":bench.sha(stock/source),
                                "cached_sha256":bench.sha(cached/source),
                                "required_lines":list(range(start,end+1))}}
        report["navigation"]=sync.compare_pair(out,doc.name,2,100,
                    args.batch_helper.resolve() if args.batch_helper else None,
                    False,transformed=overrides)
        c=report["comparison"]
        if (c["stock_pages"]==c["cached_pages"] and not c["different_pages"] and
                c["text_exact"] and not c["checkpoint_differences"] and
                report["navigation"]["passed"]):
            report["status"]="complete"
        else:
            report["status"]="mismatch"
    except (OSError,ValueError,RuntimeError,sp.SubprocessError) as error:
        report["error"]=str(error)
    save()
    print(report["status"],report["seconds"],report.get("error",""),flush=True)
    if "comparison" in report: print(report["comparison"],flush=True)
    if "navigation" in report:
        print({k:report["navigation"][k] for k in ("passed","forward","reverse")},flush=True)
    return int(report["status"]!="complete")


if __name__=="__main__":
    sys.exit(main())
