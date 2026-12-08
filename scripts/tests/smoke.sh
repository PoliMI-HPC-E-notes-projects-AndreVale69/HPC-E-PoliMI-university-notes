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
mkdir "$tmp/figures-stock"
cp "$tmp/figures/example.tex" "$tmp/figures-stock/"
run stock_figures env LATEX_PREAMBLE=off "$builder" full "$tmp/figures-stock/example.tex"
test -s "$tmp/figures-stock/tikz-cache/line.pdf"
test -s "$tmp/figures-stock/tikz-cache/circle.pdf"
run parallel env LATEX_JOBS=2 "$builder" parallel "$tmp/figures/example.tex"
test -s "$tmp/figures/tikz-cache/line.pdf"
test -s "$tmp/figures/tikz-cache/circle.pdf"
# Marker-free source uses the real begin-document boundary in auto mode.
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
run auto_cold env LATEX_PREAMBLE=auto "$builder" full "$tmp/auto/example.tex"
test -s "$tmp/auto/example.fmt"
cmp "$tmp/auto/example.tex" "$tmp/auto/original"
sha256sum "$tmp/auto/example.fmt" > "$tmp/auto.sha"
run auto_full_reuse env LATEX_PREAMBLE=auto "$builder" full "$tmp/auto/example.tex"
grep -q 'unchanged inputs; reusing verified previous build' "$tmp/auto_full_reuse.log"
run auto_forced env LATEX_PREAMBLE=auto LATEX_FORCE=1 "$builder" full "$tmp/auto/example.tex"
! grep -q 'unchanged inputs; reusing verified previous build' "$tmp/auto_forced.log"
# The forced build clears the old state; record a converged result again.
run auto_record env LATEX_PREAMBLE=auto "$builder" full "$tmp/auto/example.tex"
run auto_warm env LATEX_PREAMBLE=auto "$builder" fast "$tmp/auto/example.tex"
grep -q 'unchanged inputs; reusing verified previous build' "$tmp/auto_warm.log"
sed -i 's/x\^2/x^3/' "$tmp/auto/example.tex"
run auto_body env LATEX_PREAMBLE=auto "$builder" full "$tmp/auto/example.tex"
sha256sum -c "$tmp/auto.sha"
sed -i 's/Automatic preamble/Updated automatic preamble/' "$tmp/auto/example.tex"
run auto_preamble env LATEX_PREAMBLE=auto "$builder" full "$tmp/auto/example.tex"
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
run auto_unsafe env LATEX_PREAMBLE=auto "$builder" full "$tmp/unsafe/example.tex"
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
run index_auto env LATEX_PREAMBLE=auto "$builder" full "$tmp/index-auto/indexed.tex"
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
run auto_corrupt env LATEX_PREAMBLE=auto LATEX_FORCE=1 "$builder" full "$tmp/index-auto/indexed.tex"
grep -q 'automatic format replay failed' "$tmp/auto_corrupt.log"
test ! -e "$tmp/index-auto/.indexed.fmt.sha256"
test -s "$tmp/index-auto/indexed.pdf"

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
run pending_auto env LATEX_PREAMBLE=auto "$builder" full "$tmp/pending-auto/pending.tex"
test -s "$tmp/pending-auto/.pending.fmt.sha256"
grep -q 'HPC-PENDING-PAGE=1' "$tmp/pending-stock/pending.log"
grep -q 'HPC-PENDING-PAGE=1' "$tmp/pending-auto/pending.log"
if command -v pdftoppm >/dev/null; then
    pdftoppm -r 120 "$tmp/pending-stock/pending.pdf" > "$tmp/pending-stock.ppm"
    pdftoppm -r 120 "$tmp/pending-auto/pending.pdf" > "$tmp/pending-auto.ppm"
    cmp "$tmp/pending-stock.ppm" "$tmp/pending-auto.ppm"
fi

# A missing or incompatible optional engine must not prevent a normal build.
mkdir "$tmp/fastdump-fallback"
cp "$tmp/auto/original" "$tmp/fastdump-fallback/example.tex"
run fastdump_missing env LATEX_PREAMBLE=auto LATEX_FASTDUMP_BIN="$tmp/missing-pdftex" "$builder" full "$tmp/fastdump-fallback/example.tex"
grep -q 'FastDump unavailable' "$tmp/fastdump_missing.log"
test -s "$tmp/fastdump-fallback/.example.fmt.sha256"
# A version-compatible executable that fails during INITEX must also recover.
cat > "$tmp/failing-pdftex" <<'SH'
#!/usr/bin/env bash
if [[ "${1:-}" == --version ]]; then
    exec pdftex --version
fi
exit 1
SH
chmod +x "$tmp/failing-pdftex"
run fastdump_failed env LATEX_PREAMBLE=auto LATEX_FASTDUMP_BIN="$tmp/failing-pdftex" LATEX_FORCE=1 "$builder" full "$tmp/fastdump-fallback/example.tex"
grep -q 'FastDump failed; retrying stock format generation' "$tmp/fastdump_failed.log"
test -s "$tmp/fastdump-fallback/.example.fmt.sha256"
test -s "$tmp/fastdump-fallback/example.pdf"

echo 'All smoke tests passed.'
