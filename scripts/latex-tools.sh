#!/usr/bin/env bash
# Run a helper of the build (latex-tools/), compiling it first when needed.
set -euo pipefail
root=$(cd "$(dirname -- "$0")" && pwd)
crate="$root/latex-tools"
binary="$crate/target/release/latex-tools"
if [[ ! -x "$binary" || -n "$(find "$crate/src" "$crate/Cargo.toml" "$crate/Cargo.lock" -newer "$binary" -print -quit)" ]]; then
    # An editor started from the desktop may not have Cargo in its PATH.
    cargo=$(command -v cargo || echo "${CARGO_HOME:-$HOME/.cargo}/bin/cargo")
    [[ -x "$cargo" ]] || { echo "The LaTeX build needs Rust: install it from https://rustup.rs" >&2; exit 2; }
    echo "Compiling the LaTeX build helpers (only needed after they change)" >&2
    "$cargo" build --release --locked --quiet --manifest-path "$crate/Cargo.toml" >&2
    touch "$binary"
fi
if [[ "${1:-}" == --path ]]; then echo "$binary"; exit; fi
if [[ -n "${LATEX_TEXLIVE_BIN:-}" ]]; then export PATH="$LATEX_TEXLIVE_BIN:$PATH"; fi
LATEX_BUILDER="$root/latex-build.sh" exec "$binary" "$@"
