#!/usr/bin/env python3
"""Locate a conservative literal preamble boundary for pdfTeX formats.

This is a lexical eligibility check, not a TeX interpreter. Automatic
precompilation is opt-in because packages may have runtime side effects.
"""
import argparse
import re
import sys
from pathlib import Path

MARKER = r"\csname endofdump\endcsname"
BEGIN = r"\begin{document}"
# Reject obvious runtime primitives and alternative engine directives in
# automatically detected preambles. Explicit markers are user-authored.
UNSAFE = re.compile(
    r"\\(?:catcode|openout|write|read|openin|directlua|special|pdfximage|"
    r"pdfobj|dump|shipout|scantokens|endinput|csname|jobname|time|today|"
    r"day|month|year|input|include)\b"
)


def boundary(source, mode):
    lines = source.splitlines(keepends=True)
    markers = [i for i, line in enumerate(lines) if line.rstrip("\r\n") == MARKER]
    starts = [i for i, line in enumerate(lines) if line.rstrip("\r\n") == BEGIN]
    if mode == "off":
        return None
    if len(markers) == 1 and len(starts) == 1 and markers[0] < starts[0]:
        return "explicit", "".join(lines[:markers[0] + 1])
    if markers or mode != "auto" or len(starts) != 1:
        return None
    preamble = "".join(lines[:starts[0]])
    # Strip ordinary TeX comments. Exotic catcode changes are unsupported.
    code = "\n".join(re.split(r"(?<!\\)%", line, maxsplit=1)[0] for line in preamble.splitlines())
    if not re.search(r"(?m)^[ \t]*\\documentclass(?:\s*\[|\s*\{)", code):
        return None
    if re.search(r"(?im)^\s*%\s*!\s*TeX\s+program\s*=\s*(?!pdf(?:la)?tex\b)\S+", preamble):
        return None
    if UNSAFE.search(code) or r"\endofdump" in code or r"\begin{document}" in code:
        return None
    # The standard named TikZ workflow requires the explicit boundary for
    # its specialized discovery/worker transformations.
    if r"\tikzexternalize" in code:
        return None
    return "automatic", preamble + lines[starts[0]]



# Generate a local adaptation of the installed loader, not a replacement
# system package. The original loader and this generator are hashed in the
# format key. An unfamiliar loader must fail closed.
OPEN_HOOK = rb"\def\MYLATEX@opens {\let\MYLATEX@opens \@undefined}"
INDEX_ADAPTER = rb"""
% Local adaptation: postpone public imakeidx initialization until the
% format's stream primitives have been restored. Do not patch imakeidx.
\newcommand\HPC@deferindex[1][]{%
  \g@addto@macro\MYLATEX@opens{\makeindex[#1]}%
}
\AddToHook{package/imakeidx/after}{%
  \global\let\HPC@original@makeindex\makeindex
  \g@addto@macro\MYLATEX@opens{\let\makeindex\HPC@original@makeindex}%
  \global\let\makeindex\HPC@deferindex
}
"""


def adapter(loader, destination):
    data = loader.read_bytes()
    if data.count(OPEN_HOOK) != 1:
        raise ValueError("Unrecognized mylatexformat stream hook")
    destination.write_bytes(data.replace(OPEN_HOOK, OPEN_HOOK + b"\n" + INDEX_ADAPTER, 1))


def main():
    if len(sys.argv) == 4 and sys.argv[1] == "adapter":
        adapter(Path(sys.argv[2]), Path(sys.argv[3]))
        return 0
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("action", choices=["kind", "prefix"])
    parser.add_argument("mode", choices=["explicit", "auto", "off"])
    parser.add_argument("source", type=Path)
    args = parser.parse_args()
    result = boundary(args.source.read_text(encoding="utf-8"), args.mode)
    if not result:
        return 1
    kind, prefix = result
    if args.action == "kind":
        print(kind)
    else:
        sys.stdout.write(prefix)
    return 0


if __name__ == "__main__":
    sys.exit(main())
