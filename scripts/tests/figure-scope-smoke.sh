#!/usr/bin/env bash
# A figure typeset with only its own section must match the whole-document worker.
set -euo pipefail
root=$(cd "$(dirname "$0")/../.." && pwd)
tmp=$(mktemp -d)
trap 'rm -rf -- "$tmp"' EXIT
mkdir -p "$tmp/doc/sections"
cd "$tmp/doc"
cat > example.tex <<'TEX'
\documentclass{article}
\usepackage{tikz}
\usetikzlibrary{external}
\tikzexternalize[prefix=tikz-cache/, only named]
\newcommand{\word}{Original}
\csname endofdump\endcsname
\begin{document}
\newcounter{example}[section]
\include{sections/counters}
\include{sections/state}
\include{sections/plain}
\include{sections/figure}
\end{document}
TEX
printf '\\section{A}\\section{B}\\stepcounter{example}\\typeout{SKIPPABLE}\n' > sections/counters.tex
printf '\\renewcommand{\\word}{Redefined}\n\\tikzset{every node/.style={draw,fill=red}}\n' > sections/state.tex
printf '\\section{C}\\stepcounter{example}\\stepcounter{example}\n' > sections/plain.tex
cat > sections/figure.tex <<'TEX'
\tikzsetnextfilename{one}
\begin{tikzpicture}
\node {\word-\thesection-\theexample};
\end{tikzpicture}
TEX
fail() { echo "FAIL: $1" >&2; tail -20 "$tmp/build.log" >&2; exit 1; }
check() {
    pdftotext tikz-cache/one.pdf - | grep -q "$1" || fail "$2: wrong figure"
    echo "PASS: $2"
}
raster() { pdftoppm -r 200 tikz-cache/one.pdf | sha256sum; }
build() { LATEX_NOOP=off "$root/scripts/latex-build.sh" "$1" example.tex > "$tmp/build.log" 2>&1 || fail "$1 build"; }
reset() { rm -rf tikz-cache .example.tikz.sha256; }

LATEX_FIGURE_SCOPE=off build full
check 'Redefined-3-2' "whole document"
expected=$(raster)
for mode in full; do
    reset
    build "$mode"
    check 'Redefined-3-2' "$mode: counters and earlier definitions"
    [[ "$(raster)" == "$expected" ]] || fail "$mode: different figure"
done
[[ -s .example.figure.fmt ]] || fail "no figure format"

# Staged builds keep worker logs private, so use an edited figure to check what
# a worker typesets, with and without its format.
edit() { sed -i "s/^\\\\node.*{/\\\\node[$1] {/" sections/figure.tex; }
edit 'draw=red'
LATEX_FIGURE_SCOPE=off build full
grep -q SKIPPABLE tikz-cache/one.log || fail "the reference skipped a section"
expected=$(raster)
for format in with without; do
    edit "draw=blue"
    build full
    [[ "$(raster)" != "$expected" ]] || fail "the edit had no effect"
    if [[ "$format" == without ]]; then rm .example.figure.fmt; fi
    edit 'draw=red'
    build full
    if grep -q SKIPPABLE tikz-cache/one.log; then fail "$format format: the whole document was typeset"; fi
    [[ "$(raster)" == "$expected" ]] || fail "$format format: different edited figure"
    echo "PASS: edited figure $format format"
done

# A new day needs a new document format, but not new figures.
before=$(stat -c %y tikz-cache/one.pdf)
TZ=TOMORROW-24 build full
grep -q '^Generating' "$tmp/build.log" || fail "the date did not renew the format"
[[ "$(stat -c %y tikz-cache/one.pdf)" == "$before" ]] || fail "a new day renewed the figures"
echo "PASS: figures survive a change of date"

# A definition hidden from the lexical check: the scoped worker fails and the
# whole document must be used instead.
{ printf '\\makebox{\\typeout{x}}'; printf '{\\csname gdef\\endcsname\\hidden{Hidden}}\n'; } >> sections/plain.tex
sed -i 's/\\word-/\\hidden-/' sections/figure.tex
build full
check 'Hidden-3-2' "retry with the whole document"
grep -q SKIPPABLE tikz-cache/one.log || fail "no whole-document retry"
