#!/usr/bin/env bash
# Test latex-format.sh on small files.
set -euo pipefail
format="$(cd "$(dirname -- "$0")/.." && pwd)/latex-format.sh"
dir=$(mktemp -d)
trap 'rm -rf -- "$dir"' EXIT
fail() { echo "FAIL: $1" >&2; exit 1; }
# The name contains -s, -p and -c, which must not be taken for options.
notes="$dir/applied-statistics-pdes-computing"
mkdir -p "$notes/.hidden"
cat > "$notes/a.tex" <<'TEX'
\begin{itemize}
\item Inline \( x + y \) and 50\% of \[ a \\[.5em] b \]
\end{itemize}where it ends. % keep \( this \) and \[ this \]
\begin{lstlisting}
  \( code \) \[ code \]


	after two blank lines   
\end{lstlisting}
\node {first \\(second)};
TEX
cp "$notes/a.tex" "$notes/.hidden/b.tex"
cp "$notes/a.tex" "$dir/original.tex"

"$format" --check "$notes" > /dev/null && fail "check must report an unformatted file"
cmp -s "$notes/a.tex" "$dir/original.tex" || fail "check must not write"
"$format" --stdin < "$notes/a.tex" > "$dir/stdin.tex"
"$format" "$notes" > /dev/null
cmp -s "$notes/a.tex" "$dir/stdin.tex" || fail "files and stdin must give the same result"
echo "PASS: check, files and stdin"
for text in 'Inline $x + y$ and 50\% of' '\begin{equation*}' 'a \\[.5em] b' '% keep \( this \) and \[ this \]' '  \( code \) \[ code \]' '{first \\(second)}'; do
    grep -qF -- "$text" "$notes/a.tex" || fail "missing: $text"
done
grep -q '^where it ends' "$notes/a.tex" || fail "text after an environment"
code() { sed -n '/begin{lstlisting}/,/end{lstlisting}/p' "$1"; }
[[ "$(code "$notes/a.tex")" == "$(code "$dir/original.tex")" ]] || fail "code must not change"
echo "PASS: conversions, comments and code"
"$format" --check "$notes" > /dev/null || fail "formatting twice must change nothing"
cmp -s "$notes/.hidden/b.tex" "$dir/original.tex" || fail "hidden directories must be skipped"
echo "PASS: stable result and hidden directories"
