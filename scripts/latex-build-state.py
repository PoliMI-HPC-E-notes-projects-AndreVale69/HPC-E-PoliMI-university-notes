#!/usr/bin/env python3
"""Conservative no-op shortcut after a successful complete latexmk build.

Only used for validated note roots. A changed input, output or environment
makes it a cache miss. Never skip a build on missing/corrupt state.
"""
import datetime
import hashlib
import json
import os
from pathlib import Path
import sys
import tempfile

IGNORE_SUFFIX = (".log", ".blg", ".ilg", ".auxlock", ".build.lock",
                 ".fdb_latexmk", ".fls", ".figlist", ".makefile")
IGNORE_PREFIX = (".latex-preview", ".latex-parallel.", ".latex-build-state")
STATE = ".latex-build-state"

GENERATED_SUFFIX = (".aux", ".bbl", ".idx", ".ind", ".toc", ".out", ".lof", ".lot", ".lol",
                    ".fmt", ".fmt.sha256", ".fmt.inputs.json", ".tikz.sha256",
                    ".synctex", ".synctex.gz", ".dpth", ".dep", ".md5")
def source_guard(stem):
    root=Path.cwd().resolve()
    h=hashlib.sha256()
    for p in sorted(root.rglob("*")):
        rel=p.relative_to(root)
        if any(part.startswith(IGNORE_PREFIX) or part.startswith("."+stem+".format.") or part=="tikz-cache" for part in rel.parts):
            continue
        if not p.is_file() or p.name==stem+".pdf" or p.name.endswith(IGNORE_SUFFIX+GENERATED_SUFFIX):
            continue
        if p.is_symlink() or not p.resolve().is_relative_to(root):
            raise ValueError("Untracked symlink")
        st=p.stat()
        with p.open("rb") as f: digest=hashlib.file_digest(f,"sha256").hexdigest()
        after=p.stat()
        if (st.st_ino,st.st_size,st.st_mtime_ns,st.st_ctime_ns)!=(after.st_ino,after.st_size,after.st_mtime_ns,after.st_ctime_ns):
            raise ValueError("Input changed during snapshot")
        h.update(json.dumps((rel.as_posix(),digest),ensure_ascii=True).encode()+b"\n")
    return h.hexdigest()

def checkpoint_guard(stem):
    root=Path.cwd()
    h=hashlib.sha256()
    for p in sorted(root.rglob("*")):
        rel=p.relative_to(root)
        if any(part.startswith(IGNORE_PREFIX) or part.startswith("."+stem+".format.") for part in rel.parts):
            continue
        if not p.is_file(): continue
        if p.suffix not in {".aux",".bbl",".idx",".ind",".toc",".out",".lof",".lot",".lol",".dpth",".dep",".md5"} and not ("tikz-cache" in rel.parts and p.suffix==".pdf"):
            continue
        with p.open("rb") as f: digest=hashlib.file_digest(f,"sha256").hexdigest()
        h.update(json.dumps((rel.as_posix(),digest),ensure_ascii=True).encode()+b"\n")
    return h.hexdigest()

def snapshot(stem, fmt_key, synctex):
    root=Path.cwd().resolve()
    pdf=root/(stem+".pdf")
    fls=root/(stem+".fls")
    if not pdf.is_file() or not pdf.stat().st_size or not fls.is_file():
        raise ValueError("Missing complete output or recorder file")
    if synctex != "0":
        sync=root/(stem+(".synctex.gz" if synctex=="1" else ".synctex"))
        if not sync.is_file() or not sync.stat().st_size:
            raise ValueError("Missing SyncTeX output")
    h=hashlib.sha256()
    def feed(x): h.update(json.dumps(x,separators=(",",":"),ensure_ascii=True).encode()+b"\n")
    feed(("version",1,stem,fmt_key,synctex,datetime.date.today().isoformat()))
    for k in ("PATH","TEXINPUTS","TEXMFCNF","TEXMFHOME","TEXMFLOCAL",
              "TEXMFSYSVAR","TEXMFSYSCONFIG","TEXMFVAR","TEXMFCONFIG",
              "SOURCE_DATE_EPOCH","FORCE_SOURCE_DATE","TZ","LANG","LC_ALL"):
        feed((k,os.environ.get(k,"")))
    # Include real local inputs and outputs, including aux checkpoints and
    # cached figure PDFs. Hash bytes rather than relying on timestamps.
    for p in sorted(root.rglob("*")):
        rel=p.relative_to(root)
        if any(part.startswith(IGNORE_PREFIX) or part.startswith("."+stem+".format.") for part in rel.parts):
            continue
        if not p.is_file(): continue
        if p.name.endswith(IGNORE_SUFFIX): continue
        # Reject symlinks to mutable outside trees; the normal builder handles them.
        if p.is_symlink() or not p.resolve().is_relative_to(root):
            raise ValueError("Untracked symlink")
        st=p.stat()
        with p.open("rb") as f: digest=hashlib.file_digest(f,"sha256").hexdigest()
        after=p.stat()
        if (st.st_ino,st.st_size,st.st_mtime_ns,st.st_ctime_ns)!=(after.st_ino,after.st_size,after.st_mtime_ns,after.st_ctime_ns):
            raise ValueError("Input changed during snapshot")
        feed(("local",rel.as_posix(),digest))
    # Include actual external TeX inputs and their current metadata.
    external=set()
    for line in fls.read_text(errors="surrogateescape").splitlines():
        if line.startswith("INPUT "):
            p=Path(line[6:]).resolve()
            if not p.is_relative_to(root): external.add(p)
    for p in sorted(external):
        st=p.stat()
        feed(("external",str(p),st.st_size,st.st_mtime_ns,st.st_ctime_ns))
    feed(("external-list",len(external)))
    return h.hexdigest()

def main():
    mode,stem,key,sync,*guard=sys.argv[1:]
    state=Path(STATE)/(stem+".json")
    if mode in ("guard","checkpoint"):
        try: print(source_guard(stem) if mode=="guard" else checkpoint_guard(stem)); return 0
        except (OSError,ValueError): return 1
    if mode=="check":
        try:
            recorded=json.loads(state.read_text())
            if (guard==["fast"] or recorded.get("complete") is True) and recorded["key"]==snapshot(stem,key,sync):
                return 0
        except (OSError,ValueError,KeyError): pass
        return 1
    if mode=="clear":
        state.unlink(missing_ok=True)
        return 0
    if mode=="record":
        try:
            if len(guard) not in (1,2) or not guard[0] or source_guard(stem)!=guard[0]:
                raise ValueError("Source changed during build")
            complete=len(guard)==1
            if not complete and (not guard[1] or checkpoint_guard(stem)!=guard[1]):
                raise ValueError("Fast pass changed reference or figure checkpoints")
            value=snapshot(stem,key,sync)
            state.parent.mkdir(exist_ok=True)
            with tempfile.NamedTemporaryFile(mode="w",dir=state.parent,delete=False) as f:
                json.dump({"key":value,"complete":complete},f); tmp=f.name
            os.replace(tmp,state)
        except (OSError,ValueError):
            state.unlink(missing_ok=True)
        return 0
    return 2
if __name__=="__main__":
    sys.exit(main())
