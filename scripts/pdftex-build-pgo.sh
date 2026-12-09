#!/usr/bin/env bash
# Build a source-matched FastDump reference and apply GCC PGO to the TeX core.
set -euo pipefail
if (( $# != 3 )); then
    echo "Usage: $0 TEXLIVE_SOURCE NEW_OUTPUT_DIRECTORY TRAINING_MANIFEST.json" >&2
    exit 2
fi
scripts=$(cd "$(dirname "$0")" && pwd)
source_tree=$(realpath "$1")
destination=$(realpath -m "$2")
manifest=$(realpath "$3")
[[ -f "$manifest" && ! -e "$destination" && "$destination/" != "$source_tree/"* ]] || {
    echo 'Choose an existing manifest and a new output directory outside the source tree' >&2; exit 2;
}
[[ "$destination" != *[[:space:]]* ]] || { echo 'PGO output path must not contain whitespace' >&2; exit 2; }
jobs=${LATEX_PGO_JOBS:-3}
[[ "$jobs" =~ ^[1-9][0-9]*$ ]] || { echo 'Invalid LATEX_PGO_JOBS' >&2; exit 2; }
for cmd in gcc g++ make nm sha256sum python3; do
    command -v "$cmd" >/dev/null || { echo "Missing command: $cmd" >&2; exit 2; }
done
# Validate before spending time building the toolchain.
python3 - "$scripts/pdftex-pgo-train.py" "$manifest" <<'PY'
import importlib.util,sys
from pathlib import Path
spec=importlib.util.spec_from_file_location("train",sys.argv[1])
m=importlib.util.module_from_spec(spec);spec.loader.exec_module(m)
m.load_manifest(Path(sys.argv[2]))
PY
mkdir "$destination"
base="$destination/reference"
CC=gcc CXX=g++ LATEX_FASTDUMP_JOBS="$jobs" bash "$scripts/latex-build-fastdump.sh" "$source_tree" "$base"
build="$base/build/texk/web2c"
profiles="$destination/profiles"
mkdir "$profiles" "$destination/bin"
cp "$manifest" "$destination/training-manifest.json"
{
    gcc --version
    g++ --version
    sha256sum "$base/bin/pdftex" "$manifest"
    printf 'scope=pdftex0.c,pdftexini.c\nbase_flags=-O2\n'
} > "$destination/build-manifest.txt"
# Both stages use the same object paths; GCC profile filenames are path-sensitive.
# Only these two generated units are recompiled. The linked libraries are shared
# with the uninstrumented reference build, not reconfigured or instrumented.
objects=(pdftex-pdftex0.o pdftex-pdftexini.o)
rebuild_core() {
    local flags=$1 link=$2 label=$3 object
    for object in "${objects[@]}"; do
        [[ -f "$build/$object" ]] || { echo "Missing core object: $object" >&2; return 1; }
        rm -- "$build/$object"
    done
    make -C "$build" -j"$jobs" CFLAGS="$flags" "${objects[@]}" > "$destination/$label-compile.log" 2>&1
    make -C "$build" -j1 LDFLAGS="$link" pdftex > "$destination/$label-link.log" 2>&1
}
echo "Instrumenting the generated TeX core"
rebuild_core "-O2 -fprofile-generate=$profiles" "-fprofile-generate=$profiles" generate
nm "$build/pdftex" > "$destination/instrumented-symbols.txt"
grep -q '__gcov_' "$destination/instrumented-symbols.txt"
install -m 755 "$build/pdftex" "$destination/bin/pdftex-instrumented"
echo "Training on manifest workloads"
python3 "$scripts/pdftex-pgo-train.py" --engine "$destination/bin/pdftex-instrumented" \
    --manifest "$manifest" --output "$destination/training"
find "$profiles" -type f -name '*.gcda' -print | sort > "$destination/profile-files.txt"
for object in "${objects[@]}"; do
    grep -Fq "${object%.o}.gcda" "$destination/profile-files.txt" || {
        echo "Missing training profile for $object" >&2; exit 1;
    }
done
while IFS= read -r p; do sha256sum "$p"; done < "$destination/profile-files.txt" > "$destination/profile-checksums.txt"
echo "Rebuilding the core using observed execution profiles"
rebuild_core "-O2 -fprofile-use=$profiles -Werror=missing-profile -Werror=coverage-mismatch" "" use
# Refuse an accidentally instrumented result.
nm "$build/pdftex" > "$destination/optimized-symbols.txt"
if grep -q '__gcov_' "$destination/optimized-symbols.txt"; then
    echo 'Unexpected profiling instrumentation in optimized engine' >&2; exit 1
fi
install -m 755 "$build/pdftex" "$destination/bin/pdftex"
"$destination/bin/pdftex" --version > "$destination/version.txt"
sha256sum "$destination/bin/pdftex" >> "$destination/build-manifest.txt"
echo "PGO engine: $destination/bin/pdftex"
