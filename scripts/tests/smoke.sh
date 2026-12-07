#!/usr/bin/env bash
# Run real pdfTeX builds in disposable directories; never modify course notes.
set -euo pipefail
root=$(cd "$(dirname "$0")/../.." && pwd)
builder="$root/scripts/latex-build.sh"
tmp=$(mktemp -d)
trap 'rm -rf -- "$tmp"' EXIT
mkdir "$tmp/ordinary" "$tmp/cached" "$tmp/figures"
cat > "$tmp/ordinary/example.tex" <<'TEX'
\documentclass{article}
\begin{document}
Ordinary fallback.
\end{document}
TEX
cat > "$tmp/cached/example.tex" <<'TEX'
\documentclass{article}
\usepackage{amsmath}
\csname endofdump\endcsname
\begin{document}
Cached preamble: $x^2$.
\end{document}
TEX
cat > "$tmp/figures/example.tex" <<'TEX'
\documentclass{article}
\usepackage{tikz}
\usetikzlibrary{external}
\tikzexternalize[prefix=tikz-cache/, only named]
\csname endofdump\endcsname
\begin{document}
\tikzsetnextfilename{line}
\begin{tikzpicture}
\draw (0,0)--(1,1);
\end{tikzpicture}
\tikzsetnextfilename{circle}
\begin{tikzpicture}
\draw (0,0) circle (1);
\end{tikzpicture}
\end{document}
TEX
run() {
    local label=$1; shift
    if ! "$@" > "$tmp/$label.log" 2>&1; then
        tail -45 "$tmp/$label.log" >&2
        exit 1
    fi
    echo "PASS: $label"
}
run ordinary "$builder" full "$tmp/ordinary/example.tex"
test -s "$tmp/ordinary/example.pdf"
test ! -e "$tmp/ordinary/example.fmt"
run cold "$builder" fast "$tmp/cached/example.tex"
test -s "$tmp/cached/example.pdf"
test -s "$tmp/cached/example.fmt"
run warm "$builder" fast "$tmp/cached/example.tex"
grep -q 'unchanged inputs; reusing verified previous build' "$tmp/warm.log"
sed -i 's/Cached preamble/Updated preamble fixture/' "$tmp/cached/example.tex"
run edited "$builder" full "$tmp/cached/example.tex"
if command -v pdftotext >/dev/null; then
    pdftotext "$tmp/cached/example.pdf" - | grep -q 'Updated preamble fixture'
fi
run parallel env LATEX_JOBS=2 "$builder" parallel "$tmp/figures/example.tex"
test -s "$tmp/figures/tikz-cache/line.pdf"
test -s "$tmp/figures/tikz-cache/circle.pdf"
echo 'All smoke tests passed.'
