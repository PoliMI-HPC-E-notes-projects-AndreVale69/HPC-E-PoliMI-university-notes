#!/usr/bin/env bash
# Real TeX integration checks in disposable fixture directories.
set -euo pipefail
root=$(cd "$(dirname "$0")/../.." && pwd)
builder="$root/scripts/latex-build.sh"
tmp=$(mktemp -d)
trap 'rm -rf -- "$tmp"' EXIT
mkdir "$tmp/stock" "$tmp/isolated" "$tmp/fallback" "$tmp/tooling"
cat > "$tmp/stock/example.tex" <<'TEX'
\documentclass{article}
\usepackage{hyperref}
\usepackage{tikz}
\usetikzlibrary{external}
\tikzexternalize[prefix=tikz-cache/, only named]
\csname endofdump\endcsname
\begin{document}
\section{First}
\tikzsetnextfilename{line}
\begin{tikzpicture}
\draw (0,0)--(1,1);
\end{tikzpicture}
\section{Second}
\tikzsetnextfilename{circle}
\begin{tikzpicture}
\draw (0,0) circle (1);
\end{tikzpicture}
\end{document}
TEX
for mode in isolated fallback; do cp "$tmp/stock/example.tex" "$tmp/$mode/"; done
run() {
    local label=$1; shift
    if ! "$@" > "$tmp/$label.log" 2>&1; then
        tail -45 "$tmp/$label.log" >&2
        exit 1
    fi
    echo "PASS: $label"
}
run stock env LATEX_PREAMBLE=off "$builder" full "$tmp/stock/example.tex"
run isolated env LATEX_PREAMBLE=explicit LATEX_ISOLATED_WORKERS=on LATEX_JOBS=2 "$builder" parallel "$tmp/isolated/example.tex"
grep -q 'isolated full-document workers completed' "$tmp/isolated.log"
# Inject a failure after writing an invalid staged PDF in a disposable copy
# of the helper. The original source/tooling is never modified.
cp -a "$root/scripts/." "$tmp/tooling/"
python3 - "$tmp/tooling/pdftex-isolated-workers.py" <<'PY'
from pathlib import Path
import sys
p=Path(sys.argv[1])
s=p.read_text()
needle='    stage = stage.resolve()\n    ctx = stage / CONTEXT\n    manifest = json.loads'
assert s.count(needle)==1
p.write_text(s.replace(needle, '''    stage = stage.resolve()
    if target == "tikz-cache/circle":
        (stage / (target + ".pdf")).write_bytes(b"partial output")
        raise RuntimeError("injected fixture worker failure")
    ctx = stage / CONTEXT
    manifest = json.loads'''))
PY
run fallback env LATEX_PREAMBLE=explicit LATEX_ISOLATED_WORKERS=on LATEX_JOBS=2 "$tmp/tooling/latex-build.sh" parallel "$tmp/fallback/example.tex"
grep -q 'restoring discovery cache for serial retry' "$tmp/fallback.log"
for mode in stock isolated fallback; do
    for target in example tikz-cache/line tikz-cache/circle; do
        pdftotext -layout "$tmp/$mode/$target.pdf" "$tmp/$mode/$target.txt"
        pdftoppm -r 120 "$tmp/$mode/$target.pdf" > "$tmp/$mode/$target.ppm"
        cmp "$tmp/stock/$target.txt" "$tmp/$mode/$target.txt"
        cmp "$tmp/stock/$target.ppm" "$tmp/$mode/$target.ppm"
    done
    test ! -e "$tmp/$mode/.pdftex-isolated-workers"
done
if env LATEX_ISOLATED_WORKERS=on LATEX_WORKER_FMT=on "$builder" parallel "$tmp/isolated/example.tex" > "$tmp/incompatible.log" 2>&1; then
    echo "Incompatible worker modes were accepted" >&2; exit 1
fi
grep -q 'require stock discovery' "$tmp/incompatible.log"
echo "PASS: identical figure/document outputs, serial recovery and incompatible mode rejection"
