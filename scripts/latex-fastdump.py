#!/usr/bin/env python3
"""Run a trusted, explicitly selected pdfTeX binary against the installed tree."""
import os
from pathlib import Path
import subprocess as sp
import sys


def tex_environment():
    env = os.environ.copy()
    # Resolve using the stock installation before launching the isolated binary.
    for name in ("TEXMFROOT", "TEXMFDIST", "TEXMFSYSVAR", "TEXMFSYSCONFIG"):
        env[name] = sp.check_output(
            ["kpsewhich", "-var-value=" + name], text=True).strip()
    env["TEXMFCNF"] = sp.check_output(
        ["kpsewhich", "-expand-path=$TEXMFCNF"], text=True).strip()
    return env


def validate(binary):
    if not binary.is_absolute() or not binary.is_file() or not os.access(binary, os.X_OK):
        raise ValueError("LATEX_FASTDUMP_BIN must be an absolute executable file path")
    env = tex_environment()
    stock = sp.check_output(["pdftex", "--version"], env=env, text=True).splitlines()[0]
    alternative = sp.check_output([str(binary), "--version"], env=env, text=True).splitlines()[0]
    if alternative != stock:
        raise ValueError(f"FastDump version mismatch: {alternative}; expected {stock}")
    return env


def main():
    if len(sys.argv) < 3 or sys.argv[1] not in ("check", "run"):
        raise SystemExit("usage: latex-fastdump.py check BIN | run BIN INITEX_ARGS...")
    mode, binary = sys.argv[1], Path(sys.argv[2])
    try:
        if mode == "check":
            validate(binary)
            return
        args = sys.argv[3:]
        if not args or args[0] != "-ini":
            raise ValueError("FastDump is only used for INITEX format generation")
        # Validate once more at invocation, including the selected package tree.
        env = validate(binary)
        os.execve(str(binary), [str(binary), *args], env)
    except (OSError, ValueError, IndexError, sp.SubprocessError) as error:
        print(f"FastDump: {error}", file=sys.stderr)
        raise SystemExit(1)


if __name__ == "__main__":
    main()
