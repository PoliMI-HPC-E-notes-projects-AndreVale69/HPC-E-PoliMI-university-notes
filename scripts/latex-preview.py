#!/usr/bin/env python3
"""Fast, isolated section preview; never replace the complete document."""
import argparse
import datetime
import fcntl
import hashlib
import json
import os
from pathlib import Path
import re
import shutil
import subprocess as sp
import sys
import tempfile

SCRIPTS = Path(__file__).resolve().parent
BUILDER = SCRIPTS / "latex-build.sh"
INCLUDE = re.compile(r"(?m)^[ \t]*\\include\{([^}]+)\}")
INPUT = re.compile(r"(?m)^[ \t]*\\input\{([^}]+)\}")
SAFE = re.compile(r"[A-Za-z0-9_./-]+")
MARKER = r"\csname endofdump\endcsname"
GENERATED = {".log", ".fls", ".fdb_latexmk", ".synctex", ".synctex.gz", ".figlist", ".makefile", ".auxlock"}

def tex_environment():
    env = os.environ.copy()
    choices = ([Path(env["LATEX_TEXLIVE_BIN"])] if env.get("LATEX_TEXLIVE_BIN") else
               [Path("/usr/bin")] if env.get("LATEX_USE_SYSTEM_TEXLIVE") == "1" else
               [])
    for binpath in choices:
        if (binpath/"pdflatex").is_file():
            env["PATH"] = str(binpath)+":"+env.get("PATH","")
            return env
    if env.get("LATEX_TEXLIVE_BIN") or env.get("LATEX_USE_SYSTEM_TEXLIVE")=="1":
        raise ValueError("Requested TeX Live is unavailable")
    return env

def active_root(active):
    p = active.resolve()
    if not p.is_file():
        raise ValueError("Active file must be saved")
    for folder in p.parents:
        if folder.name != "notes":
            continue
        roots = [r for r in sorted(folder.glob("*.tex")) if re.search(r"\\documentclass(?:\s*\[|\s*\{)",r.read_text())]
        matches=[]
        def reaches(q, visited):
            q=q.resolve()
            if q==p: return True
            if q in visited or not q.is_relative_to(folder) or not q.is_file(): return False
            visited=visited|{q}
            for rel in INPUT.findall(q.read_text()):
                if not SAFE.fullmatch(rel): continue
                f=folder/rel
                if not f.is_file(): f=folder/(rel+".tex")
                if reaches(f,visited): return True
            return False
        for root in roots:
            for sec in INCLUDE.findall(root.read_text()):
                if reaches(folder/(sec+".tex"),set()): matches.append((root,sec))
        if len(matches)==1:return matches[0]
        if matches:raise ValueError("Active file belongs to multiple direct includes; select root and section explicitly")
    raise ValueError("No matching course root under notes/")

class InputHashes:
    """Reuse content hashes only when Linux file identity and ctime/mtime agree."""
    def __init__(self, path, force=False):
        self.path=path
        self.entries={}
        if not force:
            try: self.entries=json.loads(path.read_text())
            except (OSError,ValueError): pass
        self.live={}
    def digest(self, path, name):
        st=path.stat()
        identity=[st.st_dev,st.st_ino,st.st_size,st.st_mtime_ns,st.st_ctime_ns]
        item=self.entries.get(name)
        if isinstance(item,list) and len(item)==2 and item[0]==identity:
            digest=item[1]
        else:
            with path.open("rb") as f: digest=hashlib.file_digest(f,"sha256").hexdigest()
            after=path.stat()
            if identity!=[after.st_dev,after.st_ino,after.st_size,after.st_mtime_ns,after.st_ctime_ns]:
                raise ValueError("File changed while hashing: "+str(path))
        self.live[name]=[identity,digest]
        return digest
    def save(self):
        temp=self.path.with_suffix(".tmp")
        temp.write_text(json.dumps(self.live,separators=(",",":")))
        os.replace(temp,self.path)
        self.entries=self.live.copy()
        self.live={}

def key_for(root, section, env, hashes):
    folder=root.parent; stem=root.stem
    h=hashlib.sha256()
    def feed(s): h.update(str(s).encode("utf-8","surrogateescape")+b"\0")
    feed("section-preview-v3"); feed(section); feed(datetime.date.today())
    # Hash the complete local input tree conservatively: source, resources,
    # reference checkpoints and existing figure caches. Exclude only known output.
    for p in sorted(folder.rglob("*")):
        rel=p.relative_to(folder)
        if any(part.startswith((".latex-preview",".latex-parallel","."+stem+".format.")) for part in rel.parts):
            continue
        if not p.is_file(): continue
        if p.name==stem+".pdf" or p.name.endswith((".build.lock",".synctex.gz",".worker-tmp")) or p.suffix in GENERATED:
            continue
        feed(rel.as_posix())
        feed(hashes.digest(p,rel.as_posix()))
    hashes.save()
    # Include helper implementation and TeX environment/installed package metadata.
    for p in (Path(__file__),BUILDER,SCRIPTS/"latex-fmt-deps.py"):
        with p.open("rb") as f: feed(hashlib.file_digest(f,"sha256").hexdigest())
    engine=shutil.which("pdflatex",path=env.get("PATH"))
    if not engine: raise ValueError("pdfLaTeX unavailable")
    feed(engine); st=Path(engine).stat(); feed((st.st_size,st.st_mtime_ns))
    tlroot=sp.check_output(["kpsewhich","-var-value=TEXMFROOT"],env=env,text=True).strip()
    db=Path(tlroot)/"tlpkg/texlive.tlpdb"
    if db.is_file():
        st=db.stat(); feed((str(db),st.st_size,st.st_mtime_ns))
    manifest=folder/("."+stem+".fmt.inputs.json")
    feed(sp.check_output([sys.executable,str(SCRIPTS/"latex-fmt-deps.py"),"fingerprint",str(manifest)],cwd=folder,env=env,text=True))
    for k in ("PATH","TEXINPUTS","TEXMFCNF","TEXMFHOME","TEXMFLOCAL","TEXMFVAR","TEXMFCONFIG","TEXMFSYSVAR","TEXMFSYSCONFIG","SOURCE_DATE_EPOCH","TZ","LATEX_PREVIEW_UNCOMPRESSED","LATEX_PREVIEW_WITH_TOC"):
        feed((k,env.get(k,"")))
    return h.hexdigest()

def compile_preview(root,section,force=False):
    root=root.resolve(); folder=root.parent; stem=root.stem
    if not re.fullmatch(r"[A-Za-z0-9_-]+",stem):
        raise ValueError("Unsupported root filename")
    if section.endswith(".tex"): section=section[:-4]
    if not SAFE.fullmatch(section) or ".." in Path(section).parts or not section.startswith("sections/"):
        raise ValueError("Invalid include path")
    includes=INCLUDE.findall(root.read_text())
    if section not in includes or not (folder/(section+".tex")).is_file():
        raise ValueError("Select a direct include from "+root.name)
    if MARKER not in root.read_text().splitlines():
        raise ValueError("Unsupported preamble marker")
    if not (folder/(stem+".aux")).is_file() or not (folder/(section+".aux")).is_file():
        raise ValueError("Build the complete document once to establish reference checkpoints")
    env=tex_environment()
    with (folder/("."+stem+".build.lock")).open("a") as lock:
        fcntl.flock(lock,fcntl.LOCK_EX)
        outdir=folder/".latex-preview"; outdir.mkdir(exist_ok=True)
        basename=Path(section).name
        if sum(Path(s).name==basename for s in includes)>1:
            basename += "-"+hashlib.sha256(section.encode()).hexdigest()[:10]
        out=outdir/(stem+"-"+basename+".pdf")
        stamp=out.with_suffix(".json")
        hashes=InputHashes(outdir/".input-hashes.json",force)
        before=key_for(root,section,env,hashes)
        if not force and out.is_file() and stamp.is_file():
            try:
                meta=json.loads(stamp.read_text())
                if meta["key"]==before and hashlib.sha256(out.read_bytes()).hexdigest()==meta["pdf"]:
                    print("Preview cache hit: "+str(out),flush=True)
                    return out
            except (OSError,ValueError,KeyError): pass
        with tempfile.TemporaryDirectory(prefix=".latex-preview.",dir=folder.parent) as tmp:
            stage=Path(tmp)
            sp.run(["rsync","-a","--exclude=/"+stem+".pdf","--exclude=/.latex-preview/","--exclude=/*.log","--exclude=/*.synctex*","--exclude=/.*.build.lock","--exclude=/*.fls","--exclude=/*.fdb_latexmk","--exclude=/*.figlist","--exclude=/*.makefile",str(folder)+"/",str(stage)+"/"],check=True)
            main=stage/root.name
            lines=main.read_text().splitlines(keepends=True)
            hits=[i for i,l in enumerate(lines) if l.strip()==r"\begin{document}"]
            if len(hits)!=1: raise ValueError("Expected one standalone begin{document}")
            injection=r"\includeonly{"+section+"}\n"
            if env.get("LATEX_PREVIEW_UNCOMPRESSED")=="1":
                injection+=r"\pdfcompresslevel=0\pdfobjcompresslevel=0"+"\n"
            lines.insert(hits[0],injection)
            if env.get("LATEX_PREVIEW_WITH_TOC")!="1":
                # Suppress the standalone table of contents in preview only.
                # Preserve all section commands and checkpoint restoration.
                lines=[line if line.strip()!=r"\tableofcontents" else "% preview: omitted table of contents\n" for line in lines]
            main.write_text("".join(lines))
            sp.run([str(BUILDER),"ensure-format",str(main)],env=env,check=True)
            fmtstamp=stage/("."+stem+".fmt.sha256")
            tikzstamp=stage/("."+stem+".tikz.sha256")
            # Never reuse stale external figures after preamble/package changes.
            if not tikzstamp.is_file() or tikzstamp.read_bytes()!=fmtstamp.read_bytes():
                cache=stage/"tikz-cache"
                if cache.is_dir():
                    for p in cache.rglob("*"):
                        if p.is_file() and p.suffix in {".pdf",".md5",".dpth",".dep"}: p.unlink()
            if r"prefix=tikz-cache/" in main.read_text(): (stage/"tikz-cache").mkdir(exist_ok=True)
            sp.run(["pdflatex","-fmt="+stem,"-shell-escape","-synctex=0","-interaction=nonstopmode","-halt-on-error","-file-line-error",main.name],cwd=stage,env=env,check=True)
            result=stage/(stem+".pdf")
            if not result.is_file() or not result.stat().st_size: raise ValueError("No preview PDF produced")
            if key_for(root,section,env,hashes)!=before: raise ValueError("Inputs changed during preview; retry")
            data=result.read_bytes()
            # Atomic publication; failed compile keeps the last successful preview.
            temp=out.with_suffix(".pdf.tmp"); temp.write_bytes(data); os.replace(temp,out)
            temp=stamp.with_suffix(".json.tmp"); temp.write_text(json.dumps({"key":before,"pdf":hashlib.sha256(data).hexdigest()})); os.replace(temp,stamp)
            print("Preview: "+str(out),flush=True)
            return out

def main():
    parser=argparse.ArgumentParser()
    parser.add_argument("root",nargs="?",type=Path)
    parser.add_argument("section",nargs="?")
    parser.add_argument("--active",type=Path)
    parser.add_argument("--open",action="store_true")
    parser.add_argument("--force",action="store_true")
    args=parser.parse_args()
    if args.active:
        if args.root or args.section: parser.error("Use --active or root and section")
        root,section=active_root(args.active)
    else:
        if args.root is None or args.section is None: parser.error("Specify root and section, or --active")
        root,section=args.root,args.section
        if root.suffix!=".tex": root=root.with_suffix(".tex")
    out=compile_preview(root,section,args.force)
    if args.open:
        sp.Popen(["xdg-open",str(out)],start_new_session=True,stdout=sp.DEVNULL,stderr=sp.DEVNULL)
if __name__=="__main__":
    try: main()
    except (ValueError,OSError,sp.CalledProcessError) as e:
        print("Preview failed: "+str(e),file=sys.stderr)
        sys.exit(1)
