#!/usr/bin/env bash
# Build an isolated, source-matched pdfTeX with optional FastDump and GCC LTO.
set -euo pipefail
if (( $# != 3 )); then
    echo "Usage: $0 TEXLIVE_SOURCE NEW_OUTPUT_DIRECTORY stock|fastdump" >&2
    exit 2
fi
scripts=$(cd "$(dirname "$0")" && pwd)
source_tree=$(realpath "$1")
destination=$(realpath -m "$2")
variant=$3
[[ "$variant" == stock || "$variant" == fastdump ]] || { echo "Invalid engine variant" >&2; exit 2; }
[[ -f "$source_tree/texk/web2c/pdftexdir/pdftex.web" && -x "$source_tree/configure" ]] || {
    echo 'Expected an unpacked TeX Live source tree' >&2; exit 2;
}
[[ ! -e "$destination" && "$destination/" != "$source_tree/"* ]] || {
    echo 'Choose a new output directory outside the source tree' >&2; exit 2;
}
jobs=${LATEX_LTO_JOBS:-3}
lto_jobs=${LATEX_LTO_LINK_JOBS:-2}
[[ "$jobs" =~ ^[1-9][0-9]*$ && "$lto_jobs" =~ ^[1-9][0-9]*$ ]] || {
    echo 'Invalid parallel job count' >&2; exit 2;
}
for cmd in gcc g++ gcc-ar gcc-ranlib gcc-nm make patch realpath sha256sum readelf; do
    command -v "$cmd" >/dev/null || { echo "Missing command: $cmd" >&2; exit 2; }
done
expected_web_sha256=38537f10300d66d790a39ed3e55bda01fb5daf1155c2ed6d5925e7983a419c07
actual_web_sha256=$(sha256sum "$source_tree/texk/web2c/pdftexdir/pdftex.web" | cut -d' ' -f1)
[[ "$actual_web_sha256" == "$expected_web_sha256" ]] || {
    echo 'Unsupported pdfTeX WEB source; use the matching 20260301 release' >&2; exit 2;
}
mkdir -p "$destination"
cp -a "$source_tree" "$destination/source"
patch_file="$scripts/patches/pdftex-fastdump-2026.patch"
if [[ "$variant" == fastdump ]]; then
    (cd "$destination/source"; patch --batch --forward --fuzz=0 -p1 < "$patch_file")
fi
# Autoconf probes (notably Cairo float word order) inspect object
# bytes using strings; fat objects retain the native representation.
flags="-O2 -flto=$lto_jobs -ffat-lto-objects"
{
    printf 'variant=%s\nCFLAGS=%s\nCXXFLAGS=%s\nLDFLAGS=%s\n' "$variant" "$flags" "$flags" "-flto=$lto_jobs"
    gcc --version
    g++ --version
    sha256sum "$source_tree/texk/web2c/pdftexdir/pdftex.web"
    if [[ "$variant" == fastdump ]]; then sha256sum "$patch_file"; fi
} > "$destination/build-manifest.txt"
mkdir "$destination/build"
(
    cd "$destination/build"
    "$destination/source/configure" --disable-all-pkgs --enable-web2c --enable-pdftex \
        --disable-tex --disable-etex --disable-euptex --disable-uptex \
        --disable-aleph --disable-hitex --disable-luatex --disable-luajittex \
        --disable-luahbtex --disable-xetex \
        --disable-mf --disable-mflua --disable-mfluajit \
        --disable-mp --disable-pmp --disable-upmp \
        --disable-shared --without-x --disable-native-texlive-build \
        CC=gcc CXX=g++ AR=gcc-ar RANLIB=gcc-ranlib NM=gcc-nm \
        CFLAGS="$flags" CXXFLAGS="$flags" LDFLAGS="-flto=$lto_jobs" > "$destination/configure.log" 2>&1
    make -j"$jobs" > "$destination/build.log" 2>&1
)
# Verify a real LTO object and a link invocation, not merely configure flags.
obj=$(find "$destination/build/texk/web2c" -type f -name 'pdftex-pdftex0.o' -print -quit)
if [[ -z "$obj" ]]; then
    obj=$(find "$destination/build/texk/web2c" -type f -name '*pdftex*.o' -print -quit)
fi
[[ -n "$obj" ]] || { echo 'Missing pdfTeX objects' >&2; exit 1; }
readelf -SW "$obj" > "$destination/lto-sections.txt"
grep -q '\.gnu\.lto_' "$destination/lto-sections.txt" || {
    echo 'No LTO sections in pdfTeX object' >&2; exit 1;
}
grep -E -- '(^|[[:space:]])-flto=[0-9]+([[:space:]]|$).* -o pdftex([[:space:]]|$)| -o pdftex([[:space:]]|$).* -flto=' "$destination/build.log" > "$destination/lto-link.txt" || {
    echo 'No LTO pdfTeX link invocation found' >&2; exit 1;
}
mkdir "$destination/bin"
install -m 755 "$destination/build/texk/web2c/pdftex" "$destination/bin/pdftex"
"$destination/bin/pdftex" --version > "$destination/version.txt"
sha256sum "$destination/bin/pdftex" >> "$destination/build-manifest.txt"
echo "LTO engine: $destination/bin/pdftex"
