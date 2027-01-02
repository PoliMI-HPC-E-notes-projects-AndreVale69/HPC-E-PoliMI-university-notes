#!/usr/bin/env bash
# Format LaTeX sources with tex-fmt: see README.md.
#   latex-format.sh [--check] FILE|DIRECTORY...
#   latex-format.sh --stdin      (used by VS Code)
set -euo pipefail
options=(--noconfig --tabsize 4 --nowrap)

tex_fmt=$(command -v tex-fmt || echo "${CARGO_HOME:-$HOME/.cargo}/bin/tex-fmt")
[[ -x "$tex_fmt" ]] || { echo "tex-fmt is not installed: see CONTRIBUTING.md" >&2; exit 127; }

# \( \) becomes $ $, \[ \] becomes equation*, and text after \end{...} goes to a
# new line. Line breaks (\\), comments and inline code stay as they are. tex-fmt
# removes blank lines and tabs also in listings, where they are printed: it gets a
# placeholder instead of the code. Its second run only removes leftover blank lines.
format() {
    perl -e '
        use strict; use warnings; use IPC::Open2;
        my @command = @ARGV;
        binmode STDIN; binmode STDOUT;
        local $/;
        my $text = <STDIN>;
        my @code;
        my $mark = "LATEXFORMATCODE";
        die "The file contains $mark\n" if $text =~ /$mark/;
        $text =~ s{
            (?<open>\\begin\{(?<env>verbatim|Verbatim|lstlisting|minted|comment)\}[^\n]*\n)
                (?<code>.*?) (?<close>[ \t]*\\end\{\g{env}\})
          | (?<keep> \\(?:verb\*?|lstinline(?:\[[^\]\n]*\])?)(?<quote>[^\w\s\{\[*]) [^\n]*? \g{quote}
                   | \\\\ | \\% | %[^\n]* )
          | \\\( [ \t]* (?<inline>[^\n]*?) [ \t]* \\\)
          | \\\[ (?<display>(?>\\\\|(?!\\\]).)*) \\\]
          | (?<end>\\end\{[^{}\n]+\}) (?=[[:alpha:]])
        }{
            my $all = $&;
            my %m = %+;
            if (defined $m{open}) { push @code, $m{code}; "$m{open}$mark$#code;\n$m{close}" }
            elsif (defined $m{keep}) { $all }
            elsif (defined $m{end}) { "$m{end}\n" }
            elsif (defined $m{inline}) { length $m{inline} ? "\$$m{inline}\$" : $all }
            else { (my $d = $m{display}) =~ s/^\s+|\s+$//g; "\\begin{equation*}\n$d\n\\end{equation*}" }
        }gsex;
        for (1, 2) {
            open my $in, "+>", undef or die $!;
            binmode $in; print $in $text; seek $in, 0, 0;
            my $pid = open2(my $out, "<&" . fileno($in), @command);
            $text = <$out> // "";
            waitpid $pid, 0;
            exit 1 if $?;
        }
        my $restored = ($text =~ s/^[ \t]*$mark(\d+);\n/$code[$1]/gm) || 0;
        die "Lost some code\n" if $restored != @code;
        print $text;
    ' "$tex_fmt" "${options[@]}" --stdin
}

check=0
files=()
while (( $# )); do
    case "$1" in
        --stdin) format; exit;;
        --check) check=1;;
        -*) echo "Unknown option: $1" >&2; exit 2;;
        *)
            [[ -e "$1" ]] || { echo "Not found: $1" >&2; exit 2; }
            if [[ -d "$1" ]]; then
                # Skip hidden directories and the figure cache.
                mapfile -d '' -t -O "${#files[@]}" files < <(find "$1" -mindepth 1 \( -name '.*' -o -name tikz-cache \) -prune -o -type f -name '*.tex' -print0)
            else
                files+=("$1")
            fi;;
    esac
    shift
done
(( ${#files[@]} )) || { echo "Usage: $0 [--check] FILE|DIRECTORY..." >&2; exit 2; }

changed=0
new=$(mktemp)
trap 'rm -f -- "$new"' EXIT
for file in "${files[@]}"; do
    # On an error the file keeps its content.
    format < "$file" > "$new" || { echo "Cannot format $file" >&2; exit 1; }
    [[ -s "$new" || ! -s "$file" ]] || { echo "Empty result for $file" >&2; exit 1; }
    cmp -s -- "$file" "$new" && continue
    changed=$((changed + 1))
    echo "$file"
    (( check )) || cat -- "$new" > "$file"
done
if (( check )); then
    echo "$changed of ${#files[@]} files need formatting"
    (( changed == 0 ))
else
    echo "$changed of ${#files[@]} files formatted"
fi
