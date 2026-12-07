#!/usr/bin/env python3
"""Run the TikZ discovery pass using the existing native precompiled preamble."""
import os
from pathlib import Path
import re
import subprocess as sp
import sys

INCLUDE=re.compile(r"(?m)^[ \t]*\\include\{([^}]+)\}")
INPUT=re.compile(r"(?m)^[ \t]*\\input\{([^}]+)\}")
NAMED=re.compile(r"(?m)^[ \t]*\\tikzsetnextfilename\{([^}]+)\}")
SAFE=re.compile(r"[A-Za-z0-9_./-]+")
TARGET=re.compile(r"tikz-cache/[A-Za-z0-9_.-]+")
MARKER=r"\csname endofdump\endcsname"
BEGIN=r"\begin{document}"

def section_plan(source, root):
    selected=[]
    targets=[]
    def scan(p,seen):
        p=p.resolve()
        if p in seen or not p.is_relative_to(root) or not p.is_file():
            raise ValueError("unresolved or cyclic section input")
        data=p.read_text()
        result=NAMED.findall(data)
        for rel in INPUT.findall(data):
            if not SAFE.fullmatch(rel): raise ValueError("dynamic input")
            q=root/rel
            if not q.is_file(): q=root/(rel+".tex")
            result+=scan(q,seen|{p})
        return result
    for sec in INCLUDE.findall(source):
        if not SAFE.fullmatch(sec) or ".." in Path(sec).parts:
            raise ValueError("unsupported include")
        found=scan(root/(sec+".tex"),set())
        if found: selected.append(sec); targets.extend("tikz-cache/"+n for n in found)
    if not selected or len(targets)!=len(set(targets)) or any(not TARGET.fullmatch(n) for n in targets):
        raise ValueError("unsupported or ambiguous named figure list")
    return selected, targets

def main():
    mode,filename,stem=sys.argv[1:]
    root=Path.cwd().resolve()
    p=Path(filename)
    src=p.read_bytes()
    text=src.decode("utf-8")
    if mode not in ("fmt","sections") or text.count(BEGIN)!=1 or text.count(MARKER)!=1 or text.index(MARKER)>text.index(BEGIN):
        raise ValueError("unsupported preamble or discovery mode")
    injection=r"\AtBeginDocument{\tikzset{external/mode=list and make}}"+"\n"
    expected=None
    if mode=="sections":
        selected,expected=section_plan(text,root)
        injection+=r"\includeonly{"+",".join(selected)+"}\n"
        print(f"Selected {len(selected)} direct sections",flush=True)
    st=p.stat()
    try:
        p.write_text(text.replace(BEGIN,injection+BEGIN,1))
        cmd=["pdflatex","-fmt="+stem,"-draftmode","-jobname="+stem,"-shell-escape",
             "-interaction=nonstopmode","-halt-on-error","-file-line-error","-synctex=0",filename]
        sp.run(cmd,check=True)
    finally:
        p.write_bytes(src)
        os.utime(p,ns=(st.st_atime_ns,st.st_mtime_ns))
    targets=Path(stem+".figlist").read_text().splitlines()
    makefile=Path(stem+".makefile").read_text()
    if not targets or len(targets)!=len(set(targets)) or any(not TARGET.fullmatch(n) for n in targets):
        raise ValueError("invalid or empty discovery targets")
    if expected is not None and targets!=expected:
        raise ValueError("section plan and actual figure list disagree")
    if "allimages:" not in makefile or any(not Path(n+".md5").is_file() for n in targets):
        raise ValueError("incomplete discovery output")
    print(f"Discovery {mode}: {len(targets)} targets",flush=True)

if __name__=="__main__":
    try: main()
    except (OSError,ValueError,sp.CalledProcessError) as e:
        print("Accelerated discovery failed: "+str(e),file=sys.stderr)
        sys.exit(1)
