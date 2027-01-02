#!/usr/bin/env bash
# Changed figures must not read or damage the aux files of the running document.
# Optional argument: another latex-build.sh to check.
set -euo pipefail
root=$(cd "$(dirname "$0")/../.." && pwd)
builder=${1:-"$root/scripts/latex-build.sh"}
tmp=$(mktemp -d)
trap 'rm -rf -- "$tmp"' EXIT
mkdir "$tmp/doc" "$tmp/doc/sections"
cd "$tmp/doc"
cat > example.tex <<'TEX'
\documentclass{article}
\usepackage{tikz}
\usetikzlibrary{external}
\tikzexternalize[prefix=tikz-cache/, only named]
\csname endofdump\endcsname
\begin{document}
\include{sections/one}
\include{sections/two}
Last label: \ref{label-400}.
\end{document}
TEX
echo 'Second section.' > sections/two.tex
# Enough labels to flush a partial aux file before the figure is compiled.
section() {
    for i in $(seq 1 400); do echo "\\section{Title $i}\\label{label-$i} Text."; done
    printf '\\tikzsetnextfilename{figure}\n\\begin{tikzpicture}\n\\node {%s};\n\\end{tikzpicture}\n' "$1"
}
fail() { echo "FAIL: $1" >&2; tail -20 "$tmp/build.log" >&2; exit 1; }
build() { LATEX_NOOP=off "$builder" "$1" example.tex > "$tmp/build.log" 2>&1; }
check() {
    pdftotext tikz-cache/figure.pdf "$tmp/figure.txt"
    pdftotext example.pdf "$tmp/example.txt"
    grep -q "$1" "$tmp/figure.txt" || fail "$2: outdated figure"
    grep -q "$1" "$tmp/example.txt" || fail "$2: outdated figure in the document"
    if grep -rlaP '\x00' --include='*.aux' . ; then fail "$2: damaged aux file"; fi
    grep -q 'newlabel{label-400}' sections/one.aux || fail "$2: lost labels"
    echo "PASS: $2"
}
section Original > sections/one.tex
build full || fail "first build"
check Original "first build"
# Worst case: an aux file left by an earlier build of the same figure.
cp example.aux tikz-cache/figure.aux
section Second > sections/one.tex
build full || fail "rebuild"
check Second "rebuild"
section Third > sections/one.tex
build full || fail "second rebuild"
check Third "second rebuild"
section Fourth > sections/one.tex
rm -r tikz-cache
build full || fail "staged rebuild"
check Fourth "staged rebuild"
section '\undefinedmacro' > sections/one.tex
if build full; then fail "a broken figure was accepted"; fi
[[ ! -e tikz-cache/figure.pdf && ! -e tikz-cache/figure.md5 ]] || fail "a broken figure was kept in the cache"
echo "PASS: broken figure reported"
section Fixed > sections/one.tex
build full || fail "recovery"
check Fixed "recovery after an error"
