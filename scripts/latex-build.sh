#!/usr/bin/env bash
# Build a document: see README.md.
set -euo pipefail
# Use the TeX distribution on PATH, or an explicitly selected installation.
if [[ -n "${LATEX_TEXLIVE_BIN:-}" ]]; then
    [[ -x "$LATEX_TEXLIVE_BIN/pdflatex" ]] || { echo "Invalid LATEX_TEXLIVE_BIN" >&2; exit 2; }
    export PATH="$LATEX_TEXLIVE_BIN:$PATH"
elif [[ "${LATEX_USE_SYSTEM_TEXLIVE:-0}" == 1 ]]; then
    [[ -x /usr/bin/pdflatex ]] || { echo "System TeX Live not installed" >&2; exit 2; }
    export PATH="/usr/bin:/bin:$PATH"

fi
for command in pdflatex pdftex latexmk flock sha256sum rsync make; do
    command -v "$command" >/dev/null || { echo "Missing required command: $command" >&2; exit 2; }
done
if (( $# != 2 )); then echo "Usage: $0 {full|format|ensure-format} main.tex" >&2; exit 2; fi
script_dir="$(cd "$(dirname -- "$0")" && pwd)"
tools=$("$script_dir/latex-tools.sh" --path) || exit 2
mode=$1
doc=$2
case "$mode" in full|format|ensure-format) ;; *) echo "Invalid build mode: $mode" >&2; exit 2;; esac
jobs_request=${LATEX_JOBS:-}
if [[ -n "$jobs_request" && ! "$jobs_request" =~ ^[1-9][0-9]*$ ]]; then
    echo "LATEX_JOBS must be a positive integer" >&2; exit 2
fi
# Every figure worker goes through latex-shims/pdflatex, so that it cannot read or
# overwrite aux files used by the running document or by the other workers.
# PATH is changed only for the given command: it is part of the state fingerprint.
# Precompiled preamble of the figure workers, when there is one.
figure_fmt=
with_figure_shim() {
    local real
    real=$(command -v pdflatex)
    PATH="$script_dir/latex-shims:$PATH" LATEX_REAL_PDFLATEX="$real" LATEX_FIGURE_FMT="$figure_fmt" LATEX_TOOLS="$tools" "$@"
}
cd "$(dirname -- "$doc")"
file=$(basename -- "$doc")
[[ "$file" == *.tex ]] || file+=.tex
stem=${file%.tex}
[[ -f "$file" ]] || { echo "Missing source: $file" >&2; exit 2; }
# One writer per document.
exec 9>".${stem}.build.lock"
flock 9
synctex=${LATEX_SYNCTEX:--1}
case "$synctex" in -1|0|1) ;; *) echo "LATEX_SYNCTEX must be -1, 0 or 1" >&2; exit 2;; esac
opts=(-shell-escape "-synctex=$synctex" -interaction=nonstopmode -halt-on-error -file-line-error)
# Unmarked documents are precompiled up to \begin{document} when that looks safe.
preamble_mode=${LATEX_PREAMBLE:-auto}
case "$preamble_mode" in explicit|auto|off) ;; *) echo "Invalid LATEX_PREAMBLE (auto|explicit|off)" >&2; exit 2;; esac
stock_build() {
    if [[ "$mode" == format || "$mode" == ensure-format ]]; then
        echo "No supported preamble format for $file" >&2
        exit 2
    fi
    # PGF cannot create the externalization directory itself. A clean
    # checkout must also work when the preamble cache is disabled.
    if grep -Fq 'prefix=tikz-cache/' "$file"; then
        mkdir -p -- tikz-cache
    fi
    # Clear cached-build state before a standard renderer writes outputs.
    rm -f -- ".latex-build-state/$stem.json"
    local force=()
    [[ "${LATEX_FORCE:-0}" == 1 ]] && force=(-g)
    with_figure_shim latexmk "${force[@]}" -pdf "-pdflatex=pdflatex %O %S" "${opts[@]}" "$file"
}
stamp=".$stem.fmt.sha256"
manifest=".$stem.fmt.inputs.json"
rejected=".$stem.rejected.fmt.sha256"
# Set the kind of preamble, the keys of the figures and of the format, and the
# mylatexformat loader; fail when the preamble cannot be precompiled.
read_keys() {
    local values
    values=$("$tools" key "$preamble_mode" "$file") || return 1
    { read -r preamble_kind; read -r figure_key; read -r key; IFS= read -r loader_source; } <<< "$values"
}
# A format that broke a correct document is not tried again until its key changes.
if ! read_keys || [[ -f "$rejected" && "$(cat "$rejected")" == "$key" ]]; then
    stock_build
    exit
fi
format_changed=0
if [[ "$mode" == format || ! -s "$stem.fmt" || ! -f "$stamp" || "$(cat "$stamp")" != "$key" ]]; then
    # Do not publish a partial format or bind a changed source to an old dump.
    prefix_before=$("$tools" preamble prefix "$preamble_mode" "$file" | sha256sum)
    if (
        tmp=$(mktemp -d ".$stem.format.XXXXXX") || exit 1
        trap 'rm -rf -- "$tmp"' EXIT
        echo "Generating $preamble_kind precompiled preamble for $file"
        loader="$tmp/hpc-mylatexformat.ltx"
        "$tools" preamble adapter "$preamble_kind" "$loader_source" "$loader" || exit 1
        pdftex -ini -recorder -shell-escape -interaction=nonstopmode -halt-on-error -output-directory="$tmp" -jobname="$stem" '&pdflatex' "$loader" "$file" &&
        test -s "$tmp/$stem.fmt" &&
        "$tools" preamble store "$tmp/$stem.fmt" &&
        "$tools" deps capture "$file" "$tmp/$stem.fls" "$tmp/inputs.json" "$loader" &&
        test "$prefix_before" = "$("$tools" preamble prefix "$preamble_mode" "$file" | sha256sum)" &&
        mv -f -- "$tmp/$stem.fmt" "$stem.fmt" &&
        mv -f -- "$tmp/inputs.json" "$manifest"
    ); then
        :
    else
        rm -f -- "$stamp"
        echo "LaTeX: format generation failed; using ordinary renderer" >&2
        LATEX_FORCE=1 stock_build
        exit
    fi
    format_changed=1
    read_keys
    printf '%s\n' "$key" > "$stamp"
fi
# The section preview compares this key with the one of the cached figures.
figure_key_file=".$stem.figure-key.fmt.sha256"
if [[ ! -f "$figure_key_file" || "$(cat "$figure_key_file")" != "$figure_key" ]]; then
    printf '%s\n' "$figure_key" > "$figure_key_file"
fi
[[ "$mode" == format || "$mode" == ensure-format ]] && exit 0
run_cached() {
    if with_figure_shim "$@"; then return 0; fi
    [[ "$preamble_kind" == automatic ]] || return 1
    # Either the document has an error or the format cannot replace its preamble.
    echo "LaTeX: checking the error with the ordinary renderer" >&2
    LATEX_FORCE=1 stock_build || exit 1
    echo "LaTeX: automatic format replay failed; using ordinary renderer from now on" >&2
    rm -f -- "$stamp"
    printf '%s\n' "$key" > "$rejected"
    exit 0
}
# An unchanged document needs no TeX run. Explicit options must be obeyed.
state_enabled=0
source_guard=
settled=
if [[ "$stem" =~ ^[a-zA-Z0-9_-]+$ ]]; then
    if [[ "${LATEX_NOOP:-auto}" != off && "${LATEX_FORCE:-0}" != 1 && -z "${LATEX_JOBS:-}" ]]; then
        state_enabled=1
        if [[ "$format_changed" == 0 ]]; then
            if "$tools" state check "$stem" "$key" "$synctex"; then
                echo "LaTeX: unchanged inputs; reusing verified previous build"
                exit 0
            fi
            settled=$("$tools" state recorded "$stem") || settled=
        fi
        source_guard=$("$tools" state guard "$stem") || source_guard=
    fi
    # Invalidate before any operation that could replace complete output.
    "$tools" state clear "$stem"
fi
figure_fmt_file="$PWD/.$stem.figure.fmt"
figure_stamp="$PWD/.$stem.figure.fmt.sha256"
use_figure_format() {
    [[ "${LATEX_FIGURE_SCOPE:-on}" != off && -s "$figure_fmt_file" && -f "$figure_stamp" &&
        "$(cat "$figure_stamp")" == "$figure_key" ]] || return 1
    figure_fmt=$figure_fmt_file
}
# Optional: without this format the workers load the preamble as usual.
build_figure_format() {
    use_figure_format && return
    [[ "${LATEX_FIGURE_SCOPE:-on}" != off ]] || return 0
    local tmp
    tmp=$(mktemp -d "$PWD/.figure-format.XXXXXX")
    if "$tools" figures split "$file" "$tmp/latex-figure-worker.tex" 2> /dev/null &&
        "$tools" preamble adapter "$preamble_kind" "$loader_source" "$tmp/hpc-mylatexformat.ltx" &&
        pdftex -ini -shell-escape -interaction=nonstopmode -halt-on-error -output-directory="$tmp" -jobname="$stem" '&pdflatex' "$tmp/hpc-mylatexformat.ltx" "$tmp/latex-figure-worker.tex" > "$tmp/log" 2>&1 &&
        "$tools" preamble store "$tmp/$stem.fmt" &&
        [[ -s "$tmp/$stem.fmt" ]]; then
        rm -f -- "$figure_stamp"
        mv -f -- "$tmp/$stem.fmt" "$figure_fmt_file"
        printf '%s\n' "$figure_key" > "$figure_stamp"
        figure_fmt=$figure_fmt_file
    else
        echo "TikZ: no precompiled preamble for the figure workers" >&2
    fi
    rm -rf -- "$tmp"
}
use_figure_format || true
# A listing pass deliberately uses stock pdflatex: mylatexformat's everyjob
# scanner is incompatible with TeX code passed on the command line.
# Stage the placeholder PDF, aux files and figure generation in a sibling
# directory, never in the working document. Publish only successful figures.
prepare_tikz() (
    set -euo pipefail
    original=$PWD
    stage=$(mktemp -d "$original/../.latex-parallel.XXXXXX")
    trap 'rm -rf -- "$stage"' EXIT
    workers=$(nproc)
    # Conservative default; override explicitly for measured workloads.
    workers=$(( (workers + 1) / 2 ))
    (( workers > 8 )) && workers=8
    (( workers < 1 )) && workers=1
    # Keep conservative RAM headroom: each worker is budgeted 512 MiB.
    mem=$(awk '/^MemAvailable:/ {print int($2/524288)}' /proc/meminfo)
    if [[ "$mem" =~ ^[0-9]+$ ]] && (( mem > 1 && workers > mem-1 )); then workers=$((mem-1)); fi
    if [[ -n "$jobs_request" ]]; then
        workers=$jobs_request
    fi
    echo "TikZ: worker budget $workers"
    # The current notes reference local files or paths relative to their course.
    # Preserve the relative directory depth of the document in staging.
    exclude=(--exclude="/$stem.pdf" --exclude='/*.fmt' --exclude='/*.fdb_latexmk' --exclude='/*.fls' --exclude='/*.synctex*' --exclude='/*.log' --exclude='/*.figlist' --exclude='/*.makefile' --exclude='/.*.build.lock' --exclude='/.*.fmt.sha256' --exclude='/.*.fmt.inputs.json' --exclude='/.*.tikz.sha256' --exclude='/.*.format.*' --exclude='/.latex-preview/' --exclude='/.latex-build-state/')
    compare=( "${exclude[@]}" --exclude='/tikz-cache/' --exclude='*.aux' --exclude='*.auxlock' --exclude='*.bbl' --exclude='*.blg' --exclude='*.idx' --exclude='*.ind' --exclude='*.ilg' --exclude='*.toc' --exclude='*.out' --exclude='*.lof' --exclude='*.lot' --exclude='*.lol' --exclude='*.log' --exclude='*.synctex*')
    stage_inputs() {
        if [[ "$invalidate" == 1 ]]; then
            rsync -a "${exclude[@]}" --exclude='/tikz-cache/' "$original/" "$stage/"
        else
            rsync -a "${exclude[@]}" "$original/" "$stage/"
        fi
    }
    stage_inputs
    cd "$stage"
    # The shim keeps the checksum of a failed figure, which make needs to retry it.
    export LATEX_STAGED=1
    mkdir -p tikz-cache
    echo "TikZ: staged discovery and parallel generation ($workers workers)"
    # List the figures with the format of the document; if that is not possible,
    # start again from clean inputs with the ordinary renderer.
    discovered=0
    if [[ "${LATEX_FIGURE_SCOPE:-on}" != off ]] && "$tools" figures discover "$file" latex-figure-list.tex 2> /dev/null; then
        if pdflatex -fmt="$original/$stem.fmt" -jobname="$stem" -draftmode -shell-escape -interaction=nonstopmode -halt-on-error -file-line-error -synctex=0 latex-figure-list.tex > "$stage/discovery.log" 2>&1; then
            discovered=1
        else
            find "$stage" -mindepth 1 -delete
            stage_inputs
            mkdir -p tikz-cache
        fi
        rm -f latex-figure-list.tex
    fi
    if (( ! discovered )) && ! pdflatex -jobname="$stem" -shell-escape -interaction=nonstopmode -halt-on-error -file-line-error -synctex=0 "\AtBeginDocument{\tikzset{external/mode=list and make}}\input{$file}" > "$stage/discovery.log" 2>&1; then
        tail -40 "$stage/discovery.log" >&2; exit 1
    fi
    if [[ -s "$stem.figlist" && -s "$stem.makefile" ]]; then
        # The generated makefile is based on the trusted local LaTeX source.
        # Failed targets must not be accepted as completed cache files.
        printf '\n.DELETE_ON_ERROR:\n' >> "$stem.makefile"
        build_figure_format
        if ! with_figure_shim make --no-print-directory -j"$workers" -f "$stem.makefile" allimages > "$stage/make.log" 2>&1; then
            echo "TikZ: a worker failed; retrying remaining targets sequentially" >&2
            # Some TeX documents write shared aux files from external workers.
            # A serial retry is safer than publishing a partial cache.
            if ! with_figure_shim make --no-print-directory -j1 -f "$stem.makefile" allimages >> "$stage/make.log" 2>&1; then
                tail -25 "$stage/make.log" >&2
                grep -n -A6 '^!' "$stage"/tikz-cache/*.log >&2 || true
                exit 1
            fi
        fi
        while IFS= read -r figure; do
            [[ "$figure" == tikz-cache/* && -s "$figure.pdf" ]] || { echo "Missing/unsupported figure: $figure" >&2; exit 1; }
        done < "$stem.figlist"
    fi
    # Ignore all generated artifacts when verifying that the inputs did not
    # change while workers were running.
    changes=$(rsync -rlcni --delete "${compare[@]}" "$original/" "$stage/")
    if [[ -n "$changes" ]]; then
        printf 'Inputs changed during parallel build; retry:\n%s\n' "$changes" >&2; exit 1
    fi
    cd "$original"
    mkdir -p tikz-cache
    # On preamble invalidation remove only stale generated cache artifacts.
    # Excluded files (including user files) are never deleted.
    delete=()
    [[ "$invalidate" == 1 ]] && delete=(--delete)
    rsync -ac "${delete[@]}" --include='*/' --include='*.pdf' --include='*.md5' --include='*.dpth' --include='*.dep' --exclude='*' "$stage/tikz-cache/" "$original/tikz-cache/"
    printf '%s\n' "$figure_key" > "$cache_stamp"
    echo "TikZ: staged figures published"
)
prepared=0
if grep -Fq 'prefix=tikz-cache/' "$file"; then
    mkdir -p tikz-cache
    cache_stamp=".$stem.tikz.sha256"
    invalidate=0
    [[ -f "$cache_stamp" && "$(cat "$cache_stamp")" == "$figure_key" ]] || invalidate=1
    # Listing the figures takes a complete pass, so a few missing ones are left to
    # the document itself, which draws them one at a time.
    if [[ "$invalidate" == 1 ]] || (( $("$tools" figures missing "$stem") >= 8 )) ||
        [[ -z "$(find tikz-cache -type f -name '*.pdf' -print -quit)" ]]; then
        # These project documents have simple root filenames. Other filenames
        # use the regular engine path to avoid unsafe TeX command interpolation.
        if [[ "$stem" =~ ^[a-zA-Z0-9_-]+$ ]]; then
            prepare_tikz
            use_figure_format || true
            prepared=1
        fi
    fi
fi
is_settled() { [[ -n "$settled" && "$("$tools" state settled "$stem")" == "$settled" ]]; }
# Most edits change no reference, page number, index entry or citation. When the
# last build was complete, one pass is then enough; otherwise latexmk continues.
if (( ! prepared )) && is_settled; then
    run_cached pdflatex -recorder -fmt="$stem" "${opts[@]}" "$file"
    if is_settled && ! grep -aq 'Rerun to get\|Rerun LaTeX' "$stem.log"; then
        "$tools" state record "$stem" "$key" "$synctex" "$source_guard"
        exit 0
    fi
    echo "LaTeX: references changed; completing the build"
fi
force=()
if (( prepared || format_changed )) || [[ "${LATEX_FORCE:-0}" == 1 ]]; then force=(-g); fi
run_cached latexmk "${force[@]}" -pdf "-pdflatex=pdflatex -fmt=$stem %O %S" "${opts[@]}" "$file"
if (( state_enabled )); then
    "$tools" state record "$stem" "$key" "$synctex" "$source_guard"
fi
