#!/usr/bin/env bash
# Build an isolated pdfTeX from a caller-supplied, trusted TeX Live source tree.
set -euo pipefail
if (( $# != 2 )); then
    echo "Usage: $0 TEXLIVE_SOURCE NEW_OUTPUT_DIRECTORY" >&2
    exit 2
fi
scripts=$(cd "$(dirname "$0")" && pwd)
source_tree=$(realpath "$1")
destination=$(realpath -m "$2")
[[ -f "$source_tree/texk/web2c/pdftexdir/pdftex.web" && -x "$source_tree/configure" ]] || {
    echo 'Expected an unpacked TeX Live source tree' >&2; exit 2;
}
[[ ! -e "$destination" && "$destination/" != "$source_tree/"* ]] || {
    echo 'Choose a new output directory outside the source tree' >&2; exit 2;
}
jobs=${LATEX_FASTDUMP_JOBS:-4}
[[ "$jobs" =~ ^[1-9][0-9]*$ ]] || { echo 'Invalid LATEX_FASTDUMP_JOBS' >&2; exit 2; }
for cmd in cc c++ make patch realpath sha256sum; do
    command -v "$cmd" >/dev/null || { echo "Missing command: $cmd" >&2; exit 2; }
done
expected_web_sha256=38537f10300d66d790a39ed3e55bda01fb5daf1155c2ed6d5925e7983a419c07
actual_web_sha256=$(sha256sum "$source_tree/texk/web2c/pdftexdir/pdftex.web" | cut -d' ' -f1)
[[ "$actual_web_sha256" == "$expected_web_sha256" ]] || {
    echo 'Unsupported pdfTeX WEB source; use the matching 20260301 release' >&2
    exit 2
}
mkdir -p "$destination"
cp -a "$source_tree" "$destination/source"
patch_file="$scripts/patches/pdftex-fastdump-2026.patch"
(
    cd "$destination/source"
    patch --batch --forward --fuzz=0 -p1 < "$patch_file"
)
mkdir "$destination/build"
(
    cd "$destination/build"
    "$destination/source/configure" --disable-all-pkgs --enable-web2c --enable-pdftex \
        --disable-tex --disable-etex --disable-euptex --disable-uptex \
        --disable-aleph --disable-hitex --disable-luatex --disable-luajittex \
        --disable-luahbtex --disable-luajithbtex --disable-xetex \
        --disable-mf --disable-mflua --disable-mfluajit \
        --disable-mp --disable-pmp --disable-upmp \
        --disable-shared --without-x --disable-native-texlive-build \
        CFLAGS="-O2" CXXFLAGS="-O2" > "$destination/configure.log" 2>&1
    make -j"$jobs" > "$destination/build.log" 2>&1
)
mkdir "$destination/bin"
install -m 755 "$destination/build/texk/web2c/pdftex" "$destination/bin/pdftex"
"$destination/bin/pdftex" --version > "$destination/version.txt"
sha256sum "$patch_file" "$destination/bin/pdftex" > "$destination/checksums.txt"
echo "FastDump engine: $destination/bin/pdftex"
