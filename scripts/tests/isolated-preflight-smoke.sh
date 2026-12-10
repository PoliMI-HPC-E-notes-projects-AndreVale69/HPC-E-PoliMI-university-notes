#!/usr/bin/env bash
# Full-build routing must schedule multiple edits but preserve stock semantics.
set -euo pipefail
root=$(cd "$(dirname "$0")/../.." && pwd)
tmp=$(mktemp -d)
trap 'rm -rf -- "$tmp"' EXIT
for m in stock cached; do
    mkdir "$tmp/$m"
    cat > "$tmp/$m/main.tex" <<'TEX'
\documentclass{article}
\usepackage{hyperref,tikz}
\usetikzlibrary{external}
\tikzexternalize[prefix=tikz-cache/,only named]
\csname endofdump\endcsname
\begin{document}
\include{chapter}
\end{document}
TEX
    cat > "$tmp/$m/chapter.tex" <<'TEX'
\tikzsetnextfilename{one}
\begin{tikzpicture}
\node {First};
\end{tikzpicture}
\par
\tikzsetnextfilename{two}
\begin{tikzpicture}
\node {Second};
\end{tikzpicture}
TEX
done
build() {
    local m=$1; shift
    if ! env "$@" bash "$root/scripts/latex-build.sh" full "$tmp/$m/main.tex" > "$tmp/$m.stdout" 2>&1; then
        tail -40 "$tmp/$m.stdout" >&2; return 1
    fi
}
build stock LATEX_PREAMBLE=off
build cached LATEX_PREAMBLE=auto LATEX_ISOLATED_WORKERS=on LATEX_FIGURE_PREFLIGHT=on LATEX_JOBS=auto
for m in stock cached; do sed -i -e 's/{First}/{Changed A}/' -e 's/{Second}/{Changed B}/' "$tmp/$m/chapter.tex"; done
build stock LATEX_PREAMBLE=off
build cached LATEX_PREAMBLE=auto LATEX_ISOLATED_WORKERS=on LATEX_FIGURE_PREFLIGHT=on LATEX_JOBS=auto
grep -q 'preflight detected 2 changed or missing figures' "$tmp/cached.stdout"
grep -q 'isolated full-document workers completed' "$tmp/cached.stdout"
for m in stock cached; do
    pdftotext -layout "$tmp/$m/main.pdf" "$tmp/$m.txt"
    pdftoppm -r 120 "$tmp/$m/main.pdf" > "$tmp/$m.ppm"
done
cmp "$tmp/stock.txt" "$tmp/cached.txt"
cmp "$tmp/stock.ppm" "$tmp/cached.ppm"
echo 'PASS: full build schedules both edited figures and preserves output'
