#!/usr/bin/env python3
"""Fast-build routing hint, never a substitute for PGF's dependency checks."""
import hashlib,json,os,re,sys,tempfile
from pathlib import Path
NAME=re.compile(r"(?m)^[ \t]*\\tikzsetnextfilename\{([A-Za-z0-9_.-]+)\}")
FIG=re.compile(r"\\begin\{tikzpicture\}[\s\S]*?\\end\{tikzpicture\}")
INCLUDE=re.compile(r"(?m)^[ \t]*\\include\{([^}]+)\}")
INPUT=re.compile(r"(?m)^[ \t]*\\input\{([^}]+)\}")
SAFE=re.compile(r"[A-Za-z0-9_./-]+")
def scan(stem):
    root=Path.cwd().resolve()
    found={}
    seen=set()
    def visit(p):
        p=p.resolve()
        if p in seen or not p.is_relative_to(root) or not p.is_file():
            raise ValueError("ambiguous section or input")
        seen.add(p)
        s=p.read_text()
        for m in NAME.finditer(s):
            f=FIG.search(s,m.end())
            if not f or NAME.search(s,m.end(),f.start()) or m[1] in found:
                raise ValueError("ambiguous named figure")
            # Include local setup and picture source, not unrelated prose.
            found[m[1]]=hashlib.sha256((str(p.relative_to(root))+"\0"+s[m.start():f.end()]).encode()).hexdigest()
        for rel in INPUT.findall(s):
            if not SAFE.fullmatch(rel):raise ValueError("dynamic input")
            q=root/rel
            if not q.is_file():q=root/(rel+".tex")
            visit(q)
    main=root/(stem+".tex")
    for rel in INCLUDE.findall(main.read_text()):
        if not SAFE.fullmatch(rel):raise ValueError("unsupported include")
        visit(root/(rel+".tex"))
    if not found:raise ValueError("no named figures")
    return found
def main():
    mode,stem,*args=sys.argv[1:]
    state=Path(".latex-build-state")/(stem+".figure-hints.json")
    current=scan(stem)
    if mode=="snapshot":
        print(json.dumps(current,separators=(",",":"),sort_keys=True));return
    if mode=="count":
        old={}
        try:old=json.loads(state.read_text())
        except (OSError,ValueError):pass
        # First use: only missing caches are known. A newly added figure after
        # the initial snapshot also counts as changed.
        changed=[n for n,h in current.items() if (old and old.get(n)!=h) or not (Path("tikz-cache")/(n+".pdf")).is_file() or not (Path("tikz-cache")/(n+".md5")).is_file()]
        print(len(changed));return
    if mode=="record":
        if len(args)!=1 or json.loads(args[0])!=current:return
        state.parent.mkdir(exist_ok=True)
        with tempfile.NamedTemporaryFile(mode="w",dir=state.parent,delete=False) as f:
            json.dump(current,f,sort_keys=True);name=f.name
        os.replace(name,state);return
    raise ValueError("unsupported mode")
if __name__=="__main__":
    try:main()
    except (OSError,ValueError,TypeError) as e:
        print("Figure hint unavailable: "+str(e),file=sys.stderr)
        sys.exit(1)
