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
run ordinary env LATEX_PREAMBLE=off "$builder" full "$tmp/ordinary/example.tex"
test -s "$tmp/ordinary/example.pdf"
test ! -e "$tmp/ordinary/example.fmt"
run cold "$builder" full "$tmp/cached/example.tex"
test -s "$tmp/cached/example.pdf"
test -s "$tmp/cached/example.fmt"
run warm "$builder" full "$tmp/cached/example.tex"
grep -q 'unchanged inputs; reusing verified previous build' "$tmp/warm.log"
sed -i 's/Cached preamble/Updated preamble fixture/' "$tmp/cached/example.tex"
run edited "$builder" full "$tmp/cached/example.tex"
if command -v pdftotext >/dev/null; then
    pdftotext "$tmp/cached/example.pdf" - | grep -q 'Updated preamble fixture'
fi
mkdir "$tmp/figures-stock"
cp "$tmp/figures/example.tex" "$tmp/figures-stock/"
run stock_figures env LATEX_PREAMBLE=off "$builder" full "$tmp/figures-stock/example.tex"
test -s "$tmp/figures-stock/tikz-cache/line.pdf"
test -s "$tmp/figures-stock/tikz-cache/circle.pdf"
run staged_figures env LATEX_JOBS=2 "$builder" full "$tmp/figures/example.tex"
test -s "$tmp/figures/tikz-cache/line.pdf"
test -s "$tmp/figures/tikz-cache/circle.pdf"
# An unmarked document is precompiled up to its begin-document line.
mkdir "$tmp/auto"
cat > "$tmp/auto/example.tex" <<'TEX'
\documentclass{article}
\usepackage{amsmath}
\newcommand{\fixture}{Automatic preamble}
\begin{document}
\fixture: $x^2$.
\end{document}
TEX
cp "$tmp/auto/example.tex" "$tmp/auto/original"
run auto_cold "$builder" full "$tmp/auto/example.tex"
test -s "$tmp/auto/example.fmt"
cmp "$tmp/auto/example.tex" "$tmp/auto/original"
sha256sum "$tmp/auto/example.fmt" > "$tmp/auto.sha"
run auto_full_reuse "$builder" full "$tmp/auto/example.tex"
grep -q 'unchanged inputs; reusing verified previous build' "$tmp/auto_full_reuse.log"
run auto_forced env LATEX_FORCE=1 "$builder" full "$tmp/auto/example.tex"
! grep -q 'unchanged inputs; reusing verified previous build' "$tmp/auto_forced.log"
# The forced build clears the old state; record a converged result again.
run auto_record "$builder" full "$tmp/auto/example.tex"
run auto_warm "$builder" full "$tmp/auto/example.tex"
grep -q 'unchanged inputs; reusing verified previous build' "$tmp/auto_warm.log"
sed -i 's/x\^2/x^3/' "$tmp/auto/example.tex"
run auto_body "$builder" full "$tmp/auto/example.tex"
sha256sum -c "$tmp/auto.sha"
sed -i 's/Automatic preamble/Updated automatic preamble/' "$tmp/auto/example.tex"
run auto_preamble "$builder" full "$tmp/auto/example.tex"
if sha256sum -c "$tmp/auto.sha" >/dev/null 2>&1; then
    echo 'Stale format reused after preamble edit' >&2
    exit 1
fi
if command -v pdftotext >/dev/null; then
    pdftotext "$tmp/auto/example.pdf" - | grep -q 'Updated automatic preamble'
fi
run auto_disabled env LATEX_PREAMBLE=off LATEX_FORCE=1 "$builder" full "$tmp/auto/example.tex"
mkdir "$tmp/unsafe"
cat > "$tmp/unsafe/example.tex" <<'TEX'
\documentclass{article}
\newcommand{\dynamic}{\today}
\begin{document}
\dynamic
\end{document}
TEX
run auto_unsafe "$builder" full "$tmp/unsafe/example.tex"
test ! -e "$tmp/unsafe/example.fmt"

# Real index replay: compare the generated checkpoint with ordinary LaTeX.
mkdir "$tmp/index-auto" "$tmp/index-stock"
cat > "$tmp/index-auto/indexed.tex" <<'TEX'
\documentclass{article}
\usepackage[noautomatic]{imakeidx}
\makeindex
\begin{document}
An indexed example.\index{example}
\printindex
\end{document}
TEX
cp "$tmp/index-auto/indexed.tex" "$tmp/index-stock/indexed.tex"
run index_stock env LATEX_PREAMBLE=off "$builder" full "$tmp/index-stock/indexed.tex"
run index_auto "$builder" full "$tmp/index-auto/indexed.tex"
test -s "$tmp/index-auto/indexed.fmt"
test -s "$tmp/index-auto/.indexed.fmt.sha256"
cmp "$tmp/index-auto/indexed.idx" "$tmp/index-stock/indexed.idx"
cmp "$tmp/index-auto/indexed.ind" "$tmp/index-stock/indexed.ind"
if command -v pdftotext >/dev/null; then
    pdftotext -layout "$tmp/index-auto/indexed.pdf" "$tmp/index-auto.txt"
    pdftotext -layout "$tmp/index-stock/indexed.pdf" "$tmp/index-stock.txt"
    cmp "$tmp/index-auto.txt" "$tmp/index-stock.txt"
fi
# A corrupted format must not prevent a complete standard build.
printf 'invalid format\n' > "$tmp/index-auto/indexed.fmt"
run auto_corrupt env LATEX_FORCE=1 "$builder" full "$tmp/index-auto/indexed.tex"
grep -q 'automatic format replay failed' "$tmp/auto_corrupt.log"
test ! -e "$tmp/index-auto/.indexed.fmt.sha256"
test -s "$tmp/index-auto/indexed.pdf"
run auto_rejected "$builder" full "$tmp/index-auto/indexed.tex"
test ! -e "$tmp/index-auto/.indexed.fmt.sha256"
# An error of the author must not discard a good format.
sed -i 's/x\^3/\\undefinedmacro/' "$tmp/auto/example.tex"
sed -i 's/Updated automatic/Broken/' "$tmp/auto/example.tex"
if "$builder" full "$tmp/auto/example.tex" > "$tmp/broken.log" 2>&1; then echo 'Error not reported' >&2; exit 1; fi
test -s "$tmp/auto/.example.fmt.sha256"
test ! -e "$tmp/auto/.example.rejected.fmt.sha256"
sed -i 's/\\undefinedmacro/x^3/' "$tmp/auto/example.tex"
run repaired "$builder" full "$tmp/auto/example.tex"
if grep -q '^Generating' "$tmp/repaired.log"; then echo 'Good format discarded' >&2; exit 1; fi

# One pass is enough for a plain edit; changed references, index entries and
# citations must still be completed by the same command.
mkdir "$tmp/passes"
cat > "$tmp/passes/example.tex" <<'TEX'
\documentclass{article}
\usepackage[noautomatic]{imakeidx}
\makeindex
\begin{document}
See page \pageref{end} and \cite{key}. Plain.\index{one}
\newpage\label{end}End.
\bibliographystyle{plain}\bibliography{example}
\printindex
\end{document}
TEX
printf '@misc{key, title={First title}, author={A. Author}, year={2000}}\n' > "$tmp/passes/example.bib"
passes() {
    run "passes_$1" "$builder" full "$tmp/passes/example.tex"
    cp "$tmp/passes/example.tex" "$tmp/passes/example.bib" "$tmp/fresh/"
    (cd "$tmp/fresh" && rm -f example.[!tb]* example.bbl && latexmk -pdf example.tex > /dev/null 2>&1)
    cmp <(pdftotext -layout "$tmp/passes/example.pdf" -) <(pdftotext -layout "$tmp/fresh/example.pdf" -)
}
completed() { grep -q 'completing the build\|^Latexmk: ' "$tmp/passes_$1.log"; }
if command -v pdftotext >/dev/null; then
    mkdir "$tmp/fresh"
    passes first
    sed -i 's/Plain/Edited/' "$tmp/passes/example.tex"; passes plain
    if completed plain; then echo 'Useless passes after a plain edit' >&2; exit 1; fi
    sed -i 's/Edited\./&\\newpage New page./' "$tmp/passes/example.tex"; passes page; completed page
    sed -i 's/{one}/{two}/' "$tmp/passes/example.tex"; passes index; completed index
    sed -i 's/First title/Second title/' "$tmp/passes/example.bib"; passes bibliography; completed bibliography
    sed -i 's/New page/Plain again/' "$tmp/passes/example.tex"; passes again
    if completed again; then echo 'Useless passes after completion' >&2; exit 1; fi
fi

# soul typesets the same text with the faster scanner.
mkdir "$tmp/soul" "$tmp/soul-stock"
cat > "$tmp/soul/example.tex" <<'TEX'
\documentclass{article}
\usepackage[T1]{fontenc}
\usepackage{xcolor}
\usepackage{soul}
\begin{document}
\typeout{FASTSOUL=\csname @firstofone\endcsname{\expandafter\meaning\csname SOUL@dotoken\endcsname}}
\hl{Plain text, ``quoted'' -- dashes --- it's 100\% \emph{emphasized \textbf{bold}} words\footnote{Note.}
with $x^2+y$, \mbox{a box}, caf\'e, café, naïve~tie, {\itshape group}, a/b \& c: [1] (2)! End?}
\ul{Underlined \textit{italic} words}, \st{struck out}, \so{spaced out}, \caps{Capitals}.
\end{document}
TEX
cp "$tmp/soul/example.tex" "$tmp/soul-stock/"
run soul_stock env LATEX_PREAMBLE=off "$builder" full "$tmp/soul-stock/example.tex"
run soul_fast "$builder" full "$tmp/soul/example.tex"
grep -q '@firstoftwo' <(tr -d '\n' < "$tmp/soul/example.log" | grep -o 'FASTSOUL=.\{200\}')
if grep -q '@firstoftwo' <(tr -d '\n' < "$tmp/soul-stock/example.log" | grep -o 'FASTSOUL=.\{200\}'); then exit 1; fi
if command -v pdftoppm >/dev/null; then
    cmp <(pdftoppm -r 200 "$tmp/soul-stock/example.pdf") <(pdftoppm -r 200 "$tmp/soul/example.pdf")
fi
echo 'PASS: soul_identical'

# Section preview, with a figure and a nested file.
mkdir -p "$tmp/course/notes/sections"
sed 's/^\\tikzsetnextfilename{line}/\\include{sections\/one}\n\\include{sections\/two}\n&/' "$tmp/figures/example.tex" > "$tmp/course/notes/example.tex"
printf '\\section{First}\n' > "$tmp/course/notes/sections/one.tex"
printf '\\section{Second}\n\\input{sections/inner}\n' > "$tmp/course/notes/sections/two.tex"
printf 'Nested text.\n' > "$tmp/course/notes/sections/inner.tex"
preview() { "$root/scripts/latex-tools.sh" preview "$tmp/course/notes/sections/inner.tex"; }
if preview > "$tmp/early.log" 2>&1; then echo 'Preview without a complete build' >&2; exit 1; fi
run preview_document "$builder" full "$tmp/course/notes/example.tex"
sum=$(sha256sum "$tmp/course/notes/example.pdf")
run preview preview
pdf="$tmp/course/notes/.latex-preview/example-sections-two.pdf"
if command -v pdftotext >/dev/null; then
    pdftotext "$pdf" "$tmp/preview.txt"
    grep -q '2 Second\|^2$' "$tmp/preview.txt"
    grep -q 'Nested text' "$tmp/preview.txt"
    if grep -q First "$tmp/preview.txt"; then echo 'Preview of the wrong section' >&2; exit 1; fi
fi
run preview_reused preview
grep -q '^Preview unchanged' "$tmp/preview_reused.log"
printf 'Edited text.\n' > "$tmp/course/notes/sections/inner.tex"
run preview_edited preview
grep -q '^Preview: ' "$tmp/preview_edited.log"
[[ "$sum" == "$(sha256sum "$tmp/course/notes/example.pdf")" ]]
[[ -z "$(find "$tmp/course" -maxdepth 1 -name '.latex-preview.*')" ]]

# A package may enqueue deferred writes in the preamble. The format loader
# must restore them before document startup, not at a later page break.
mkdir "$tmp/pending-stock" "$tmp/pending-auto"
cat > "$tmp/pending-stock/pending.sty" <<'TEX'
\ProvidesPackage{pending}
\write16{HPC-PENDING-PAGE=\thepage}
TEX
cat > "$tmp/pending-stock/pending.tex" <<'TEX'
\documentclass{article}
\usepackage{pending}
\begin{document}
First page.
\newpage
Second page.
\newpage
Third page.
\end{document}
TEX
cp "$tmp/pending-stock/"* "$tmp/pending-auto/"
run pending_stock env LATEX_PREAMBLE=off "$builder" full "$tmp/pending-stock/pending.tex"
run pending_auto "$builder" full "$tmp/pending-auto/pending.tex"
test -s "$tmp/pending-auto/.pending.fmt.sha256"
grep -q 'HPC-PENDING-PAGE=1' "$tmp/pending-stock/pending.log"
grep -q 'HPC-PENDING-PAGE=1' "$tmp/pending-auto/pending.log"
if command -v pdftoppm >/dev/null; then
    pdftoppm -r 120 "$tmp/pending-stock/pending.pdf" > "$tmp/pending-stock.ppm"
    pdftoppm -r 120 "$tmp/pending-auto/pending.pdf" > "$tmp/pending-auto.ppm"
    cmp "$tmp/pending-stock.ppm" "$tmp/pending-auto.ppm"
fi

echo 'All smoke tests passed.'
