#!/usr/bin/env bash
# A meaningful preamble edit must invalidate externalized figures.
set -euo pipefail
root=$(cd "$(dirname "$0")/../.." && pwd)
tmp=$(mktemp -d)
trap 'rm -rf -- "$tmp"' EXIT
for mode in stock cached fresh; do mkdir "$tmp/$mode"; done
cat > "$tmp/stock/main.tex" <<'TEX'
\documentclass{article}
\usepackage{tikz}
\usetikzlibrary{external}
\tikzexternalize[prefix=tikz-cache/,only named]
\newcommand{\diagramlabel}{Old label}
\csname endofdump\endcsname
\begin{document}
\tikzsetnextfilename{diagram}
\begin{tikzpicture}
\node[draw] at (0,0) {\diagramlabel};
\end{tikzpicture}
\end{document}
TEX
for mode in cached fresh; do cp "$tmp/stock/main.tex" "$tmp/$mode/"; done
build() {
    local mode=$1; shift
    if ! env "$@" bash "$root/scripts/latex-build.sh" full "$tmp/$mode/main.tex" > "$tmp/$mode.stdout" 2>&1; then
        tail -30 "$tmp/$mode.stdout" >&2; return 1
    fi
}
build stock LATEX_PREAMBLE=off
build cached LATEX_PREAMBLE=auto LATEX_ISOLATED_WORKERS=on LATEX_JOBS=2
for mode in stock cached fresh; do
    sed -i 's/{Old label}/{New label}/' "$tmp/$mode/main.tex"
done
build stock LATEX_PREAMBLE=off
build cached LATEX_PREAMBLE=auto LATEX_ISOLATED_WORKERS=on LATEX_JOBS=2
build fresh LATEX_PREAMBLE=off
for mode in stock cached fresh; do
    pdftotext -layout "$tmp/$mode/tikz-cache/diagram.pdf" "$tmp/$mode.txt"
    pdftoppm -r 120 "$tmp/$mode/main.pdf" > "$tmp/$mode.ppm"
    echo "$mode: $(tr -d '\f\n' < "$tmp/$mode.txt")"
done
grep -q 'New label' "$tmp/fresh.txt"
cmp "$tmp/fresh.txt" "$tmp/cached.txt"
cmp "$tmp/fresh.ppm" "$tmp/cached.ppm"
if cmp -s "$tmp/stock.ppm" "$tmp/fresh.ppm"; then
    echo "Stock incremental refreshed this fixture"
else
    echo "Stock incremental reused an obsolete figure; fresh stock is the correctness oracle"
fi
echo "PASS: cached invalidation matches fresh stock after a meaningful preamble edit"
