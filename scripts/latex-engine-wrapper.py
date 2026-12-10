#!/usr/bin/env python3
"""Create stable opt-in pdfTeX launchers for an independent trusted engine."""
import argparse
import hashlib
import importlib.util
import json
import os
from pathlib import Path
import shlex
import shutil
import sys
import tempfile

SCRIPTS = Path(__file__).resolve().parent
spec = importlib.util.spec_from_file_location("fastdump", SCRIPTS / "latex-fastdump.py")
fastdump = importlib.util.module_from_spec(spec)
spec.loader.exec_module(fastdump)
KEYS = ("TEXMFROOT", "TEXMFDIST", "TEXMFSYSVAR", "TEXMFSYSCONFIG", "TEXMFCNF")


def digest(path):
    with path.open("rb") as stream:
        return hashlib.file_digest(stream, "sha256").hexdigest()


def launcher(engine, engine_hash, environment, program):
    if program not in ("pdftex", "pdflatex"):
        raise ValueError("Unsupported engine alias")
    q = shlex.quote
    lines = ["#!/usr/bin/env bash", "set -euo pipefail",
             "# Experimental engine SHA-256: " + engine_hash]
    # Do not let the isolated binary infer the installed TeX tree from its path.
    lines.extend("export " + k + "=" + q(environment[k]) for k in KEYS)
    lines += ['actual=$(sha256sum -- ' + q(str(engine)) + ' | cut -d" " -f1)',
              '[[ "$actual" == ' + q(engine_hash) +
              ' ]] || { echo "Experimental pdfTeX binary changed" >&2; exit 1; }']
    args = [str(engine), "-progname=" + program, "-no-mktex=fmt"]
    if program == "pdflatex":
        args += ["-fmt=pdflatex"]
    lines.append("exec " + " ".join(q(x) for x in args) + ' "$@"')
    return "\n".join(lines) + "\n"


def install(engine, out):
    if out.exists() or out.is_symlink() or out.is_relative_to(SCRIPTS.parent):
        raise ValueError("Choose a new wrapper directory outside the repository")
    environment = fastdump.validate(engine)
    engine_hash = digest(engine)
    out.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(prefix=".engine-wrapper-", dir=out.parent) as tmp:
        stage = Path(tmp)
        for program in ("pdftex", "pdflatex"):
            script = stage / program
            script.write_text(launcher(engine, engine_hash, environment, program))
            script.chmod(0o755)
        manifest = {"version":1,"engine":str(engine),"engine_sha256":engine_hash,
                    "environment":{k:environment[k] for k in KEYS},
                    "wrappers":{p:digest(stage/p) for p in ("pdftex","pdflatex")}}
        (stage/"manifest.json").write_text(json.dumps(manifest,indent=2)+"\n")
        if digest(engine)!=engine_hash:
            raise ValueError("Engine changed during wrapper creation")
        stage.rename(out)
    return manifest


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--engine",type=Path,required=True)
    parser.add_argument("--output",type=Path,required=True)
    args=parser.parse_args()
    try:
        install(args.engine.resolve(),args.output.absolute())
    except (OSError,ValueError) as error:
        parser.exit(1,f"Engine wrapper: {error}\n")
    print(args.output.absolute())


if __name__=="__main__":
    main()
