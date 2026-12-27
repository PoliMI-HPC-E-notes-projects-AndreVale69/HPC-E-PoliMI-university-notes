#!/usr/bin/env bash
# Fast edit builds, complete latexmk builds and staged parallel TikZ generation.
set -euo pipefail
# Use the TeX distribution on PATH, or an explicitly selected installation.
if [[ -n "${LATEX_TEXLIVE_BIN:-}" ]]; then
    [[ -x "$LATEX_TEXLIVE_BIN/pdflatex" ]] || { echo "Invalid LATEX_TEXLIVE_BIN" >&2; exit 2; }
    export PATH="$LATEX_TEXLIVE_BIN:$PATH"
elif [[ "${LATEX_USE_SYSTEM_TEXLIVE:-0}" == 1 ]]; then
    [[ -x /usr/bin/pdflatex ]] || { echo "System TeX Live not installed" >&2; exit 2; }
    export PATH="/usr/bin:/bin:$PATH"

fi
for command in python3 pdflatex pdftex latexmk flock sha256sum; do
    command -v "$command" >/dev/null || { echo "Missing required command: $command" >&2; exit 2; }
done
if (( $# != 2 )); then echo "Usage: $0 {fast|full|parallel|format|ensure-format} main.tex" >&2; exit 2; fi
script_dir="$(cd "$(dirname -- "$0")" && pwd)"
worker_helper="$script_dir/latex-section-worker.py"
isolated_helper="$script_dir/pdftex-isolated-workers.py"
dep_helper="$script_dir/latex-fmt-deps.py"
mode=$1
doc=$2
case "$mode" in fast|full|parallel|format|ensure-format) ;; *) echo "Invalid build mode: $mode" >&2; exit 2;; esac
jobs_request=${LATEX_JOBS:-}
if [[ -n "$jobs_request" && "$jobs_request" != auto && ! "$jobs_request" =~ ^[1-9][0-9]*$ ]]; then
    echo "LATEX_JOBS must be auto or a positive integer" >&2; exit 2
fi
isolated_workers=${LATEX_ISOLATED_WORKERS:-off}
case "$isolated_workers" in on|off) ;; *) echo "LATEX_ISOLATED_WORKERS must be on or off" >&2; exit 2;; esac
if [[ "$isolated_workers" == on ]]; then
    if [[ "${LATEX_WORKER_FMT:-off}" == on || "${LATEX_SECTION_WORKERS:-off}" == on || "${LATEX_DISCOVERY:-stock}" != stock && "${LATEX_DISCOVERY:-stock}" != auto ]]; then
        echo "Isolated full-document workers require stock discovery and no specialized worker format" >&2
        exit 2
    fi
fi
# Every figure worker goes through latex-shims/pdflatex, so that it cannot read or
# overwrite aux files used by the running document or by the other workers.
# PATH is changed only for the given command: it is part of the state fingerprint.
with_figure_shim() {
    local real
    real=$(command -v pdflatex)
    PATH="$script_dir/latex-shims:$PATH" LATEX_REAL_PDFLATEX="$real" "$@"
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
# Automatic detection is opt-in; explicit markers remain the default.
preamble_mode=${LATEX_PREAMBLE:-explicit}
if [[ "$preamble_mode" == adaptive ]]; then
    if [[ "$mode" == format || "$mode" == ensure-format ]]; then
        echo "Use LATEX_PREAMBLE=auto or explicit for format-only requests" >&2
        exit 2
    fi
    preamble_mode=$(python3 "$script_dir/latex-adaptive.py" choose "$file" "${LATEX_BENCHMARK_REPORT:-}") || preamble_mode=off
fi
case "$preamble_mode" in explicit|auto|off) ;; *) echo "Invalid LATEX_PREAMBLE (explicit|auto|adaptive|off)" >&2; exit 2;; esac
preamble_helper="$script_dir/latex-preamble.py"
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
    exit
}
if ! preamble_kind=$(python3 "$preamble_helper" kind "$preamble_mode" "$file"); then
    stock_build
fi
stamp=".$stem.fmt.sha256"
manifest=".$stem.fmt.inputs.json"
fastdump_helper="$script_dir/latex-fastdump.py"
fastdump_bin=
if [[ -n "${LATEX_FASTDUMP_BIN:-}" ]]; then
    if python3 "$fastdump_helper" check "$LATEX_FASTDUMP_BIN"; then
        fastdump_bin="$LATEX_FASTDUMP_BIN"
    else
        echo "LaTeX: FastDump unavailable; using stock format generator" >&2
    fi
fi
dump_format() {
    if [[ -n "$fastdump_bin" ]]; then
        echo "LaTeX: generating format with FastDump"
        if python3 "$fastdump_helper" run "$fastdump_bin" "$@"; then
            return 0
        fi
        # A failed generator must never publish a partial format.
        rm -f -- "$tmp/$stem.fmt" "$tmp/$stem.fls"
        echo "LaTeX: FastDump failed; retrying stock format generation" >&2
    fi
    pdftex "$@"
}

compute_key() {
    {
        printf '%s\n' "$preamble_kind" "$preamble_mode"
        python3 "$preamble_helper" prefix "$preamble_mode" "$file" || return 1
        sha256sum "$preamble_helper" "$dep_helper" "$(command -v pdftex)"
        if [[ -n "$fastdump_bin" ]]; then
            sha256sum "$fastdump_helper" "$fastdump_bin"
        fi
        date +%F
        pdftex --version
        for input in "$(kpsewhich mylatexformat.ltx)" "$(kpsewhich -engine=pdftex -format=fmt pdflatex.fmt || true)"; do
            if [[ -f "$input" ]]; then sha256sum "$input"; fi
        done
        python3 "$dep_helper" fingerprint "$manifest"
        tlroot=$(kpsewhich -var-value=TEXMFROOT)
        if [[ -f "$tlroot/tlpkg/texlive.tlpdb" ]]; then
            stat -c '%n:%s:%y' "$tlroot/tlpkg/texlive.tlpdb"
        fi
    } | sha256sum | cut -d' ' -f1
}
key=$(compute_key)
format_changed=0
if [[ "$mode" == format || ! -s "$stem.fmt" || ! -f "$stamp" || "$(cat "$stamp")" != "$key" ]]; then
    # Do not publish a partial format or bind a changed source to an old dump.
    prefix_before=$(python3 "$preamble_helper" prefix "$preamble_mode" "$file" | sha256sum)
    if (
        tmp=$(mktemp -d ".$stem.format.XXXXXX") || exit 1
        trap 'rm -rf -- "$tmp"' EXIT
        echo "Generating $preamble_kind precompiled preamble for $file"
        loader=mylatexformat.ltx
        capture_extra=()
        if [[ "$preamble_mode" == auto ]]; then
            loader="$tmp/hpc-mylatexformat.ltx"
            python3 "$preamble_helper" adapter "$(kpsewhich mylatexformat.ltx)" "$loader" || exit 1
            capture_extra=("$loader")
        fi
        dump_format -ini -recorder -shell-escape -interaction=nonstopmode -halt-on-error -output-directory="$tmp" -jobname="$stem" '&pdflatex' "$loader" "$file" &&
        test -s "$tmp/$stem.fmt" &&
        python3 "$dep_helper" capture "$file" "$tmp/$stem.fls" "$tmp/inputs.json" "${capture_extra[@]}" &&
        test "$prefix_before" = "$(python3 "$preamble_helper" prefix "$preamble_mode" "$file" | sha256sum)" &&
        mv -f -- "$tmp/$stem.fmt" "$stem.fmt" &&
        mv -f -- "$tmp/inputs.json" "$manifest"
    ); then
        :
    else
        rm -f -- "$stamp"
        echo "LaTeX: format generation failed; using ordinary renderer" >&2
        LATEX_FORCE=1 stock_build
    fi
    format_changed=1
    key=$(compute_key)
    printf '%s\n' "$key" > "$stamp"
fi
[[ "$mode" == format || "$mode" == ensure-format ]] && exit 0
run_cached() {
    if [[ "$preamble_mode" != auto && -z "$fastdump_bin" ]]; then
        with_figure_shim "$@"
        return
    fi
    if with_figure_shim "$@"; then
        return 0
    fi
    rm -f -- "$stamp"
    if [[ "$preamble_mode" == auto ]]; then
        echo "LaTeX: automatic format replay failed; retrying with ordinary renderer" >&2
    else
        echo "LaTeX: FastDump format replay failed; retrying with ordinary renderer" >&2
    fi
    LATEX_FORCE=1 stock_build
}
# A previous converged build can satisfy an unchanged full, fast or parallel request.
# Explicit tuning/diagnostic overrides must execute the requested renderer.
state_helper="$script_dir/latex-build-state.py"
state_enabled=0
source_guard=
if [[ "$stem" =~ ^[a-zA-Z0-9_-]+$ ]]; then
    if [[ "${LATEX_NOOP:-auto}" != off && "${LATEX_FORCE:-0}" != 1 && -z "${LATEX_JOBS:-}${LATEX_WORKER_FMT:-}${LATEX_SECTION_WORKERS:-}${LATEX_PARALLEL:-}${LATEX_DISCOVERY:-}${LATEX_FIGURE_PREFLIGHT:-}${LATEX_ISOLATED_WORKERS:-}" ]]; then
        state_enabled=1
        if [[ "$format_changed" == 0 ]] && python3 "$state_helper" check "$stem" "$key" "$synctex" "$mode"; then
            echo "LaTeX: unchanged inputs; reusing verified previous build"
            exit 0
        fi
        source_guard=$(python3 "$state_helper" guard "$stem" "$key" "$synctex") || source_guard=
    fi
    # Invalidate before any operation that could replace complete output.
    python3 "$state_helper" clear "$stem" "$key" "$synctex"
fi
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
    if [[ "$jobs_request" == auto ]]; then
        workers=$(python3 "$script_dir/latex-worker-budget.py" "$(nproc)")
    elif [[ -n "$jobs_request" ]]; then
        workers=$jobs_request
    fi
    if [[ "${LATEX_PARALLEL:-auto}" == off ]]; then workers=1; fi
    echo "TikZ: worker budget $workers"
    [[ "$workers" =~ ^[1-9][0-9]*$ ]] || { echo "LATEX_JOBS must be positive" >&2; exit 2; }
    # The current notes reference local files or paths relative to their course.
    # Preserve the relative directory depth of the document in staging.
    exclude=(--exclude="/$stem.pdf" --exclude='/*.fmt' --exclude='/*.fdb_latexmk' --exclude='/*.fls' --exclude='/*.synctex*' --exclude='/*.log' --exclude='/*.figlist' --exclude='/*.makefile' --exclude='/.*.build.lock' --exclude='/.*.fmt.sha256' --exclude='/.*.fmt.inputs.json' --exclude='/.*.tikz.sha256' --exclude='/.*.format.*' --exclude='/.latex-preview/' --exclude='/latex-worker-generated.tex' --exclude='/latex-worker-generated.fmt' --exclude='/latex-worker-generated.log' --exclude='/latex-worker-generated.makefile' --exclude='/latex-worker-generated-cache/' --exclude='/.latex-section-workers/' --exclude='/.pdftex-isolated-workers/' --exclude='/.latex-build-state/' --exclude='/.latex-memo-result/' --exclude='/.latex-memo-backup/')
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
    worker_cache_ready=0
    worker_cache_failed=0
    worker_cache="$original/.$stem.worker.fmt"
    worker_stamp="$original/.$stem.worker.fmt.sha256"
    # Tie the worker binary to the actual main preamble inputs and builder code.
    worker_key=$(printf '%s\n' "$key" "$(sha256sum "$script_dir/latex-build.sh" | cut -d' ' -f1)" | sha256sum | cut -d' ' -f1)
    echo "TikZ: staged discovery and parallel generation ($workers workers)"
    discovered=0
    discovery_mode=${LATEX_DISCOVERY:-auto}
    if [[ "$discovery_mode" == auto ]]; then
        discovery_mode=stock
    fi
    case "$discovery_mode" in stock|fmt|sections) ;; *) echo "Invalid LATEX_DISCOVERY" >&2; exit 2;; esac
    if [[ "$discovery_mode" != stock ]]; then
        cp --reflink=auto "$original/$stem.fmt" "$stage/$stem.fmt"
        if python3 "$script_dir/latex-discovery.py" "$discovery_mode" "$file" "$stem" > "$stage/discovery.log" 2>&1; then
            discovered=1
            echo "TikZ: accelerated discovery ($discovery_mode)"
        else
            echo "TikZ: accelerated discovery failed; restarting clean stock discovery" >&2
            tail -8 "$stage/discovery.log" >&2
            cd "$original"
            rm -rf -- "$stage"
            stage=$(mktemp -d "$original/../.latex-parallel.XXXXXX")
            stage_inputs
            cd "$stage"
            mkdir -p tikz-cache
        fi
    fi
    if (( ! discovered )); then
        if ! pdflatex -jobname="$stem" -shell-escape -interaction=nonstopmode -halt-on-error -file-line-error -synctex=0 "\AtBeginDocument{\tikzset{external/mode=list and make}}\input{$file}" > "$stage/discovery.log" 2>&1; then
            tail -40 "$stage/discovery.log" >&2; exit 1
        fi
    fi
    if [[ -s "$stem.figlist" && -s "$stem.makefile" ]]; then
        # The generated makefile is based on the trusted local LaTeX source.
        # Failed targets must not be accepted as completed cache files.
        printf '\n.DELETE_ON_ERROR:\n' >> "$stem.makefile"
        # Opt in only for the document validated against the original renderer.
        # Keep the traditional makefile and the cache snapshot for a safe retry.
        # Other documents use the original path until independently validated.
        built=0
        if [[ "$isolated_workers" == on ]]; then
            # This opt-in path never lets concurrent workers write root aux
            # files. Restore all figure artifacts before any serial fallback.
            if python3 "$isolated_helper" prepare "$stem" > "$stage/isolated-prepare.log" 2>&1; then
                if make --no-print-directory -j"$workers" -f .pdftex-isolated-workers/workers.makefile allimages > "$stage/isolated-make.log" 2>&1; then
                    built=1
                    echo "TikZ: isolated full-document workers completed"
                else
                    echo "TikZ: isolated workers failed; restoring discovery cache for serial retry" >&2
                    tail -10 "$stage/isolated-make.log" >&2
                    rsync -a --delete .pdftex-isolated-workers/snapshot/tikz-cache/ tikz-cache/
                fi
                rm -rf -- .pdftex-isolated-workers
            else
                echo "TikZ: isolated workers unsupported; using serial generation" >&2
                tail -6 "$stage/isolated-prepare.log" >&2
            fi
            if (( ! built )); then
                if ! make --no-print-directory -j1 -f "$stem.makefile" allimages > "$stage/make.log" 2>&1; then
                    tail -25 "$stage/make.log" >&2
                    exit 1
                fi
                built=1
            fi
        fi
        if (( ! built )) && [[ "${LATEX_WORKER_FMT:-off}" == on ]]; then
            # Avoid generating a format for a cache hit or only one missing figure.
            pending=$(make -n --no-print-directory -f "$stem.makefile" allimages 2>/dev/null | awk '/^pdflatex / {n++} END {print n+0}') || pending=0
            if (( pending >= 2 )); then
                if python3 - "$file" "$stem" <<'PYWORKER'
from pathlib import Path
import re,sys
file,stem=sys.argv[1:]
src=Path(file).read_text()
a=r'\tikzexternalize[prefix=tikz-cache/, only named]'
b=r'\tcbset{shield externalize} % Protect tcolorbox environments from externalization'
c=r'\csname endofdump\endcsname'
if not (src.count(a)==src.count(b)==src.count(c)==1 and src.index(a)<src.index(c) and src.index(b)<src.index(c)):
    raise SystemExit('Unsupported preamble structure; use stock TikZ')
# Do not move any other preamble code or change the user's source.
src=src.replace(a,'').replace(b,'').replace(c,c+'\n'+r'\def\tikzexternalrealjob{'+stem+'}\n'+a+'\n'+b)
mf=Path(stem+'.makefile').read_text()
pattern=r'(?m)^(\tpdflatex .*?-jobname "([^"]+)") "\\def\\tikzexternalrealjob\{'+re.escape(stem)+r'\}\\input\{'+re.escape(stem)+r'\}"$'
targets=Path(stem+'.figlist').read_text().splitlines()
if not targets or any(not re.fullmatch(r'tikz-cache/[A-Za-z0-9_.-]+',t) for t in targets):
    raise SystemExit('Unsupported TikZ target names')
def replace(m):
    if m[2] not in targets: raise ValueError('Unknown target')
    return m[1].replace('pdflatex ','pdflatex -fmt=latex-worker-generated ',1)+' latex-worker-generated.tex'
mf,n=re.subn(pattern,replace,mf)
if n!=len(targets) or re.search(r'(?m)^\tpdflatex (?!-fmt=latex-worker-generated )',mf):
    raise SystemExit('Unsupported generated Makefile')
Path('latex-worker-generated.tex').write_text(src)
Path('latex-worker-generated.makefile').write_text(mf)
PYWORKER
                then
                    if [[ -s "$worker_cache" && -f "$worker_stamp" && "$(cat "$worker_stamp")" == "$worker_key" ]]; then
                        cp --reflink=auto "$worker_cache" latex-worker-generated.fmt
                        echo "TikZ: reused dedicated worker format"
                    elif pdftex -ini -shell-escape -interaction=nonstopmode -halt-on-error -jobname=latex-worker-generated '&pdflatex' mylatexformat.ltx latex-worker-generated.tex > "$stage/worker-format-build.log" 2>&1 && [[ -s latex-worker-generated.fmt ]]; then
                        worker_cache_ready=1
                        echo "TikZ: generated dedicated worker format"
                    else
                        rm -f latex-worker-generated.fmt
                        worker_cache_failed=1
                    fi
                    if [[ -s latex-worker-generated.fmt ]]; then
                        echo "TikZ: dedicated precompiled worker format ($pending targets)"
                        cp -a tikz-cache latex-worker-generated-cache
                        worker_makefile=latex-worker-generated.makefile
                        launch=(with_figure_shim)
                        if [[ "${LATEX_SECTION_WORKERS:-off}" == on ]] && python3 "$worker_helper" prepare "$stem" > "$stage/section-prepare.log" 2>&1; then
                            worker_makefile=.latex-section-workers/workers.makefile
                            launch=()
                            echo "TikZ: isolated section-local workers"
                        fi
                        if "${launch[@]}" make --no-print-directory -j"$workers" -f "$worker_makefile" allimages > "$stage/make.log" 2>&1; then
                            built=1
                        else
                            worker_cache_ready=0
                            worker_cache_failed=1
                            echo "TikZ: optimized workers failed; restoring staged cache and using stock workers" >&2
                            rsync -a --delete latex-worker-generated-cache/ tikz-cache/
                        fi
                    else
                        echo "TikZ: worker format generation failed; using stock workers" >&2
                    fi
                fi
            fi
        fi
        if (( ! built )) && ! with_figure_shim make --no-print-directory -j"$workers" -f "$stem.makefile" allimages > "$stage/make.log" 2>&1; then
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
    if (( worker_cache_failed )); then
        rm -f "$worker_stamp"
    elif (( worker_cache_ready )); then
        cp --reflink=auto "$stage/latex-worker-generated.fmt" "$worker_cache.tmp"
        mv -f "$worker_cache.tmp" "$worker_cache"
        printf '%s\n' "$worker_key" > "$worker_stamp.tmp"
        mv -f "$worker_stamp.tmp" "$worker_stamp"
    fi
    printf '%s\n' "$key" > "$cache_stamp"
    echo "TikZ: staged figures published"
)
figure_hint=
hint_pending=0
hint_helper="$script_dir/latex-figure-hint.py"
if [[ "$stem" =~ ^[a-zA-Z0-9_-]+$ ]]; then
    if [[ "${LATEX_FIGURE_PREFLIGHT:-auto}" != off ]]; then
        figure_hint=$(python3 "$hint_helper" snapshot "$stem" 2>/dev/null) || figure_hint=
        if [[ ( "$mode" == fast || "$mode" == full ) && -n "$figure_hint" && "${LATEX_FIGURE_PREFLIGHT:-auto}" == on ]]; then
            hint_pending=$(python3 "$hint_helper" count "$stem" 2>/dev/null) || hint_pending=0
            [[ "$hint_pending" =~ ^[0-9]+$ ]] || hint_pending=0
        fi
    fi
fi
record_figure_hint() {
    if [[ -n "$figure_hint" ]]; then
        python3 "$hint_helper" record "$stem" "$figure_hint" 2>/dev/null || true
    fi
}
prepared=0
hint_threshold=4
if [[ "$isolated_workers" == on && "${LATEX_FIGURE_PREFLIGHT:-auto}" == on ]]; then
    hint_threshold=2
fi
if grep -Fq 'prefix=tikz-cache/' "$file"; then
    mkdir -p tikz-cache
    cache_stamp=".$stem.tikz.sha256"
    invalidate=0
    [[ -f "$cache_stamp" && "$(cat "$cache_stamp")" == "$key" ]] || invalidate=1
    if [[ "$invalidate" == 1 ]] || { [[ "${LATEX_PARALLEL:-auto}" != off ]] && { [[ "$mode" == parallel || "$hint_pending" -ge "$hint_threshold" ]] || [[ -z "$(find tikz-cache -type f -name '*.pdf' -print -quit)" ]]; }; }; then
        # These project documents have simple root filenames. Other filenames
        # use the regular engine path to avoid unsafe TeX command interpolation.
        if [[ "$stem" =~ ^[a-zA-Z0-9_-]+$ ]]; then
            if (( hint_pending >= hint_threshold )); then echo "TikZ: preflight detected $hint_pending changed or missing figures"; fi
            prepare_tikz
            prepared=1
        fi
    fi
fi
# A cold build is always complete, even when requested through fast on-save.
if [[ "$mode" == fast && "$prepared" == 0 && "$format_changed" == 0 && -s "$stem.pdf" && -s "$stem.aux" ]]; then
    if [[ "$state_enabled" == 1 ]]; then
        checkpoints=$(python3 "$state_helper" checkpoint "$stem" "$key" "$synctex") || checkpoints=
        run_cached pdflatex -recorder -fmt="$stem" "${opts[@]}" "$file"
        record_figure_hint
        python3 "$state_helper" record "$stem" "$key" "$synctex" "$source_guard" "$checkpoints"
        exit 0
    fi
    run_cached pdflatex -fmt="$stem" "${opts[@]}" "$file"
    record_figure_hint
    exit 0
fi
force=()
if (( prepared || format_changed )) || [[ "${LATEX_FORCE:-0}" == 1 ]]; then force=(-g); fi
if [[ "$state_enabled" == 1 ]]; then
    # Cold fast builds also run the complete latexmk convergence loop.
    if [[ -z "$source_guard" ]]; then
        source_guard=$(python3 "$state_helper" guard "$stem" "$key" "$synctex") || source_guard=
    fi
    run_cached latexmk "${force[@]}" -pdf "-pdflatex=pdflatex -fmt=$stem %O %S" "${opts[@]}" "$file"
    record_figure_hint
    python3 "$state_helper" record "$stem" "$key" "$synctex" "$source_guard"
else
    run_cached latexmk "${force[@]}" -pdf "-pdflatex=pdflatex -fmt=$stem %O %S" "${opts[@]}" "$file"
    record_figure_hint
fi
