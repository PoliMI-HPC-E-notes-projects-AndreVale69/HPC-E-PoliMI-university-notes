#!/usr/bin/env python3
"""Report candidate document roots and build capabilities without compiling."""
import argparse
import importlib.util
import json
import re
import subprocess
from pathlib import Path


spec = importlib.util.spec_from_file_location("preamble", Path(__file__).with_name("latex-preamble.py"))
preamble = importlib.util.module_from_spec(spec)
spec.loader.exec_module(preamble)


def inventory(root):
    # Scan tracked sources only: do not discover nested worktrees, private
    # previews, or generated worker documents.
    result = subprocess.check_output(
        ["git", "-C", str(root), "ls-files", "-z", "--", "*.tex"]
    )
    documents = []
    for name in result.decode("utf-8", "surrogateescape").split("\0"):
        if not name:
            continue
        path = root / name
        if not path.is_file():
            continue
        source = path.read_text(encoding="utf-8")
        # This is a lexical capability hint, not a TeX interpreter.
        if not re.search(r"(?m)^[ \t]*\\documentclass(?:\s*\[|\s*\{)", source):
            continue
        marker = r"\csname endofdump\endcsname" in source.splitlines()
        external = "prefix=tikz-cache/" in source
        includes = re.findall(r"(?m)^[ \t]*\\include\{([^{}]+)\}", source)
        documents.append(
            {
                "path": name,
                "preamble_marker": marker,
                "automatic_preamble_candidate": bool(preamble.boundary(source, "auto")),
                "named_tikz_cache_hint": external,
                "direct_include_count": len(includes),
                "default_path": "precompiled" if marker else "latexmk",
            }
        )
    return documents


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("root", nargs="?", type=Path, default=Path.cwd())
    parser.add_argument("--json", action="store_true", help="Emit structured JSON")
    args = parser.parse_args()
    rows = inventory(args.root.resolve())
    if args.json:
        print(json.dumps(rows, indent=2))
    else:
        print("Preamble  Auto candidate  Named TikZ  Includes  Document")
        for r in rows:
            print(
                f"{'yes' if r['preamble_marker'] else 'no':9} "
                f"{'yes' if r['automatic_preamble_candidate'] else 'no':15} "
                f"{'yes' if r['named_tikz_cache_hint'] else 'no':11} "
                f"{r['direct_include_count']:8}  {r['path']}"
            )
        print(f"\n{len(rows)} candidate document roots (static inspection only).")


if __name__ == "__main__":
    main()
