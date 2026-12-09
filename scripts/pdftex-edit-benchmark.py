#!/usr/bin/env python3
"""Benchmark explicit, sequential source edits in disposable document copies."""
import argparse
import importlib.util
import json
import os
from pathlib import Path
import shutil
import subprocess as sp
import sys

SCRIPTS = Path(__file__).resolve().parent


def load(name):
    spec = importlib.util.spec_from_file_location(name, SCRIPTS / (name + ".py"))
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


bench = load("latex-benchmark")
workers = load("pdftex-worker-benchmark")
sync = load("synctex-check")


def apply_edit(root, edit):
    if set(edit) != {"name","file","old","new"} or not all(isinstance(v,str) for v in edit.values()):
        raise ValueError("Invalid edit declaration")
    path=root/edit["file"]
    if not path.resolve().is_relative_to(root.resolve()) or path.is_symlink() or not path.is_file():
        raise ValueError("Edit must target an existing local source")
    if path.suffix not in (".tex",".sty") or not edit["old"] or edit["old"]==edit["new"]:
        raise ValueError("Expected a nontrivial TeX edit")
    text=path.read_text()
    if text.count(edit["old"])!=1:
        raise ValueError("Edit must have exactly one matching source span")
    path.write_text(text.replace(edit["old"],edit["new"],1))


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--document",required=True)
    parser.add_argument("--manifest",type=Path,required=True)
    parser.add_argument("--output",type=Path,required=True)
    parser.add_argument("--jobs",type=int,default=6)
    parser.add_argument("--batch-helper",type=Path)
    parser.add_argument("--timeout",type=int,default=2400)
    args=parser.parse_args()
    root,out=SCRIPTS.parent,args.output.resolve()
    if out.exists() or out.is_relative_to(root) or min(args.jobs,args.timeout)<1:
        parser.error("Use a new output directory outside the repository and positive limits")
    env={k:v for k,v in os.environ.items() if not k.startswith("LATEX_")}
    if os.environ.get("LATEX_TEXLIVE_BIN"):
        env["PATH"]=os.environ["LATEX_TEXLIVE_BIN"]+os.pathsep+env["PATH"]
    inventory=json.loads(sp.check_output([sys.executable,str(SCRIPTS/"latex-inventory.py"),str(root),"--json"],env=env))
    if args.document not in {r["path"] for r in inventory}:
        parser.error("Select an inventory document")
    edits=json.loads(args.manifest.read_text())
    if not isinstance(edits,list) or not edits or len(edits)>30:
        parser.error("Provide an array of 1–30 explicit edits")
    helper=args.batch_helper.resolve() if args.batch_helper else None
    document=Path(args.document)
    out.mkdir(parents=True)
    seed=out/"seed"
    seed.mkdir()
    source=bench.tracked_copy(root,document,seed)
    # Verify the full edit sequence on the seed's independent trial copy first.
    preflight=out/"preflight"
    shutil.copytree(seed,preflight)
    for edit in edits:apply_edit(preflight,edit)
    shutil.rmtree(preflight)
    paths={m:out/m for m in ("stock","cached")}
    for d in paths.values():shutil.copytree(seed,d)
    flags={"LATEX_JOBS":str(args.jobs),"LATEX_ISOLATED_WORKERS":"on"}
    environment=lambda:sp.check_output([sys.executable,str(SCRIPTS/"latex-adaptive.py"),"environment"],env=env,text=True).strip()
    tools=lambda:{**workers.tool_hashes(),Path(__file__).name:bench.sha(Path(__file__)),
                  "synctex-check.py":bench.sha(SCRIPTS/"synctex-check.py")}
    report={"version":1,"kind":"edit-experiment-not-calibration","document":args.document,
            "source_sha256":source,"manifest_sha256":bench.sha(args.manifest),
            "jobs":args.jobs,"environment_key":environment(),"tools":tools(),"steps":[]}
    def save():
        tmp=out/"report.tmp";tmp.write_text(json.dumps(report,indent=2)+"\n");tmp.replace(out/"report.json")
    save()
    for i,edit in enumerate([None,*edits]):
        label=f"step-{i}"
        step={"name":edit["name"] if edit else "cold","status":"incomplete","runs":{}}
        report["steps"].append(step)
        try:
            if edit:
                for d in paths.values():apply_edit(d,edit)
            logs=out/label
            logs.mkdir()
            for mode in (("stock","cached") if i%2==0 else ("cached","stock")):
                run=bench.run_build(paths[mode],document,mode,label,logs,
                        {**env,**(flags if mode=="cached" else {})},args.timeout,force=not i)
                run.update(workers.classify((logs/run["log"]).read_text(errors="replace")))
                step["runs"][mode]=run
                save()
                if run["returncode"] or (mode=="cached" and not run["format_used"]):
                    raise ValueError("Renderer failed or fell back")
            step["comparison"]=bench.compare(paths["stock"],paths["cached"],document.stem,logs,label,120)
            step["navigation"]=sync.compare_pair(out,document.name,2,60,helper,False)
            if not workers.equivalent(step["comparison"]) or not step["navigation"]["passed"]:
                raise ValueError("Edit output or navigation mismatch")
            if tools()!=report["tools"] or environment()!=report["environment_key"]:
                raise ValueError("Toolchain changed")
            step["status"]="complete"
        except (OSError,ValueError,sp.SubprocessError) as error:
            step["error"]=str(error)
        save()
        print(label,step["name"],step["status"],{m:r["seconds"] for m,r in step["runs"].items()},step.get("error",""),flush=True)
        if step["status"]!="complete":return 1
    return 0


if __name__=="__main__":
    sys.exit(main())
