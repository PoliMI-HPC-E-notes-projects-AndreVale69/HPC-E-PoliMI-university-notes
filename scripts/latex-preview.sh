#!/usr/bin/env bash
# Fast isolated preview of a direct include, or the include containing an active file.
set -euo pipefail
exec python3 "$(cd "$(dirname -- "$0")" && pwd)/latex-preview.py" "$@"
