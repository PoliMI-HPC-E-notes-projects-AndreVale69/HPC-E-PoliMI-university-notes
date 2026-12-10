#!/usr/bin/env python3
"""Compare isolated renderer worker counts against fresh stock output.

Reports are experimental, never adaptive calibration. All source copies,
builds and validation artifacts are isolated from the working document.
"""
import argparse
import importlib.util
import json
import os
from pathlib import Path
import shutil
import statistics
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


def order(counts, repetition):
    offset = repetition % len(counts)
    return counts[offset:] + counts[:offset]


def validated(comparison, navigation):
    return workers.equivalent(comparison) and navigation["passed"]


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--document", action="append")
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--jobs", type=int, nargs="+", default=[6])
    parser.add_argument("--runs", type=int, default=1)
    parser.add_argument("--timeout", type=int, default=2400)
    parser.add_argument("--candidate-wrapper", type=Path,
                        help="Trusted pinned engine wrapper directory for cached candidates only")
    parser.add_argument("--batch-helper", type=Path)
    parser.add_argument("--verify-batch", action="store_true")
    parser.add_argument("--lines-per-file", type=int, default=2)
    parser.add_argument("--reverse-points", type=int, default=60)
    args = parser.parse_args()
    root, out = SCRIPTS.parent, args.output.resolve()
    if out.exists() or out.is_relative_to(root):
        parser.error("Use a new report directory outside the repository")
    if (len(set(args.jobs)) != len(args.jobs) or
            min(args.jobs + [args.runs, args.timeout]) < 1 or max(args.jobs) > 128):
        parser.error("Use unique positive worker counts and positive runs/timeout")
    if args.lines_per_file < 0 or args.reverse_points < 0 or (args.verify_batch and not args.batch_helper):
        parser.error("Invalid navigation options")
    helper = args.batch_helper.resolve() if args.batch_helper else None
    if helper and not os.access(helper, os.X_OK):
        parser.error("Batch helper is not executable")
    env = {k:v for k,v in os.environ.items() if not k.startswith("LATEX_")}
    if os.environ.get("LATEX_TEXLIVE_BIN"):
        env["PATH"] = os.environ["LATEX_TEXLIVE_BIN"] + os.pathsep + env["PATH"]
    candidate_env = dict(env)
    wrapper = args.candidate_wrapper.resolve() if args.candidate_wrapper else None

    def wrapper_key():
        if not wrapper:
            return None
        manifest = json.loads((wrapper/"manifest.json").read_text())
        engine = Path(manifest["engine"])
        if manifest["version"] != 1 or bench.sha(engine) != manifest["engine_sha256"]:
            raise ValueError("Invalid candidate engine fingerprint")
        for name in ("pdftex", "pdflatex"):
            if not os.access(wrapper/name, os.X_OK) or bench.sha(wrapper/name) != manifest["wrappers"][name]:
                raise ValueError("Invalid candidate engine wrapper")
        return {"path":str(wrapper),"manifest_sha256":bench.sha(wrapper/"manifest.json"),
                "engine_sha256":manifest["engine_sha256"]}

    if wrapper:
        candidate_env["PATH"] = str(wrapper) + os.pathsep + env["PATH"]
    candidate_key = wrapper_key()
    inventory = json.loads(sp.check_output([sys.executable, str(SCRIPTS/"latex-inventory.py"),
                                          str(root), "--json"], env=env))
    known = {x["path"] for x in inventory}
    documents = args.document or sorted(known)
    if len(set(documents)) != len(documents) or not set(documents) <= known:
        parser.error("Select unique inventory documents")
    out.mkdir(parents=True)
    tools = lambda: {**workers.tool_hashes(), **{p.name:bench.sha(p) for p in
                    (Path(__file__), SCRIPTS/"synctex-check.py")}}
    environment = lambda: sp.check_output([sys.executable, str(SCRIPTS/"latex-adaptive.py"),
                                           "environment"], env=env, text=True).strip()
    report = {"version":1,"kind":"worker-sweep-not-calibration",
              "revision":sp.check_output(["git","-C",str(root),"rev-parse","HEAD"],text=True).strip(),
              "tools":tools(),"environment_key":environment(),"jobs":args.jobs,
              "batch_helper_sha256":bench.sha(helper) if helper else None,
              "verify_batch":args.verify_batch,"candidate_wrapper":candidate_key,"documents":[]}

    def save():
        tmp=out/"report.tmp"
        tmp.write_text(json.dumps(report,indent=2)+"\n")
        tmp.replace(out/"report.json")

    def check_environment():
        if (tools()!=report["tools"] or environment()!=report["environment_key"] or wrapper_key()!=candidate_key or
                (helper and bench.sha(helper)!=report["batch_helper_sha256"])):
            raise ValueError("Toolchain changed during worker sweep")

    save()
    for i,name in enumerate(documents,1):
        document=Path(name)
        dest=out/f"{i:02d}-{document.stem}"
        dest.mkdir()
        seed=dest/"seed"
        seed.mkdir()
        row={"document":name,"status":"incomplete","trials":[]}
        report["documents"].append(row)
        try:
            row["source_sha256"]=bench.tracked_copy(root,document,seed)
            for rep in range(args.runs):
                check_environment()
                trial=dest/f"trial-{rep+1}"
                trial.mkdir()
                stock=trial/"stock"
                shutil.copytree(seed,stock)
                result={"repetition":rep+1,"variants":[]}
                row["trials"].append(result)
                logs=trial/"stock-logs"
                logs.mkdir()
                result["stock"]=bench.run_build(stock,document,"stock","cold",logs,env,args.timeout)
                save()
                if result["stock"]["returncode"]:
                    raise ValueError("Stock reference failed")
                print(name,"stock",result["stock"]["seconds"],flush=True)
                for n in order(args.jobs,rep):
                    variant=trial/f"jobs-{n}"
                    variant.mkdir()
                    cached=variant/"cached"
                    shutil.copytree(seed,cached)
                    (variant/"stock").symlink_to(stock,target_is_directory=True)
                    v={"jobs":n,"status":"incomplete"}
                    result["variants"].append(v)
                    try:
                        check_environment()
                        run=bench.run_build(cached,document,"cached","cold",variant,
                            {**candidate_env,"LATEX_JOBS":str(n),"LATEX_ISOLATED_WORKERS":"on"},args.timeout)
                        run.update(workers.classify((variant/run["log"]).read_text(errors="replace")))
                        v["run"]=run
                        save()
                        if run["returncode"] or not run["format_used"]:
                            raise ValueError("Cached renderer failed or fell back")
                        v["comparison"]=bench.compare(stock,cached,document.stem,variant,"cold",120)
                        v["navigation"]=sync.compare_pair(variant,document.name,args.lines_per_file,
                                                        args.reverse_points,helper,args.verify_batch)
                        check_environment()
                        if not validated(v["comparison"],v["navigation"]):
                            raise ValueError("PDF or navigation equivalence failed")
                        if run["serial_recovery"]:
                            raise ValueError("Isolated path used serial recovery")
                        v["status"]="complete"
                    except (OSError,ValueError,sp.SubprocessError) as error:
                        v["error"]=str(error)
                    save()
                    print(name,"jobs",n,v["status"],v.get("run",{}).get("seconds"),v.get("error",""),flush=True)
            row["summary"]={}
            for n in args.jobs:
                values=[v for t in row["trials"] for v in t["variants"] if v["jobs"]==n]
                if len(values)==args.runs and all(v["status"]=="complete" for v in values):
                    row["summary"][str(n)]={"median_seconds":statistics.median(v["run"]["seconds"] for v in values),
                        "isolation_exercised":all(v["run"]["isolated_completed"] for v in values)}
            if len(row["summary"])==len(args.jobs):
                row["status"]="complete"
        except (OSError,ValueError,sp.SubprocessError) as error:
            row["error"]=str(error)
            print(name,"INCOMPLETE",error,flush=True)
        save()
    return int(any(d["status"]!="complete" for d in report["documents"]))


if __name__=="__main__":
    sys.exit(main())
