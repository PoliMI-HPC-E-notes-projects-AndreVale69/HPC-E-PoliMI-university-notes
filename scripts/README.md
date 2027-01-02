# LaTeX build

How the notes are compiled, and why it is fast. To set up your computer and
compile with VS Code, read [CONTRIBUTING.md](../CONTRIBUTING.md) first.

**Security:** the build uses shell escape, as TikZ externalization requires. Compile
only sources and packages you trust.

| File | Purpose |
| --- | --- |
| `latex-build.sh` | Builds a document. |
| `latex-format.sh` | Formats the sources with tex-fmt. |
| `latex-tools.sh` | Runs the other commands. It compiles `latex-tools/` when its sources change. |
| `latex-tools/` | The helper program, in Rust. |
| `latex-shims/pdflatex` | Draws one TikZ figure. Used only by the build. |
| `tests/` | Tests with real LaTeX documents. |

## Commands

```bash
scripts/latex-build.sh MODE main.tex
```

| Mode | Behavior |
| --- | --- |
| `full` | Complete build, or reuse of the last one when nothing changed. The default in VS Code. |
| `format`, `ensure-format` | Only precompile the preamble: always, or when it is outdated. |

```bash
scripts/latex-tools.sh inventory                      # documents and what is cached
scripts/latex-tools.sh preview [--force] [--open] section.tex
scripts/latex-tools.sh compare [--warm-runs N] [--dpi N] main.tex
```

```bash
scripts/latex-format.sh [--check] FILE|DIRECTORY...
```

`latex-format.sh` runs tex-fmt, and converts `\( \)` to `$ $` and `\[ \]` to `equation*`.
It takes the code out of the listings before tex-fmt and puts it back afterwards,
because tex-fmt removes blank lines and tabs there too, and they are printed in the PDF.

`preview` typesets only the section that contains a file, in a private copy.
`compare` builds the tracked sources both with and without the optimizations, in
temporary copies, and compares every page and the text. Use it after changing the
build or a preamble.

## What makes it fast

**Precompiled preamble.** Loading the packages is done once: mylatexformat saves the
result in a format, stored uncompressed because TeX reads it at every start. The
preamble ends at a `\csname endofdump\endcsname` line, or else at `\begin{document}`.
Without that line, a preamble containing primitives such as `\input`, `\write` or
`\today` is not precompiled. The format is renewed when the preamble, a file it
loads, the TeX installation, the build code or the date changes.

**Figures.** Named TikZ figures (`prefix=tikz-cache/`) are drawn once. A TikZ worker
normally typesets the whole document for one figure. Here it typesets only the
section with the figure and the earlier sections that define something outside a
group; the counters of the others come from their aux files. When this is not
clearly possible, or fails, the worker typesets the whole document. Workers write in
private directories, so they cannot damage the aux files in use. Figures are renewed
when they, the preamble or the build code change. When all of them, or at least
eight, are missing, they are drawn in parallel before the document.

**Highlighted text.** For every character in `\hl`, the soul package goes through its
list of about 60 commands. In precompiled documents, letters and punctuation skip
that search. This is done only when the installed soul has the known definition.

**Only the passes needed.** After a complete build, the hashes of all inputs and
outputs are recorded. If nothing changed, TeX does not run. After an edit, one pass
is made: if the references, contents, index and bibliography data stay the same, the
build is complete. Otherwise latexmk makes the other passes.

## Limits

- The checks read the sources as text and do not interpret TeX. A definition hidden from them that changes a figure without an error is not noticed: use `compare` when in doubt.
- When a build with an automatic format fails, the ordinary one runs too. If it succeeds, the format is discarded until its inputs change.
- A figure that prints `\today` keeps the date on which it was drawn, as in ordinary TikZ externalization.
- A package installed later with the name of an already loaded one may not be noticed. Run the `format` mode after changing TeX search paths.

## Options

| Variable | Purpose |
| --- | --- |
| `LATEX_FORCE=1` | Build even when nothing changed. |
| `LATEX_PREAMBLE` | `auto` (default), `explicit` (only documents with the marker line), `off` (ordinary pdfLaTeX). |
| `LATEX_FIGURE_SCOPE=off` | Typeset the whole document for every figure. |
| `LATEX_JOBS` | Figures drawn at the same time. Default: half of the logical CPUs, at most eight, limited by the free memory. |
| `LATEX_NOOP=off` | Do not reuse an unchanged build. |
| `LATEX_SYNCTEX` | `-1` (uncompressed, default), `0` (off), `1` (compressed). |
| `LATEX_TEXLIVE_BIN` | Directory of the TeX programs to use. |

If a build behaves strangely, run it with `LATEX_FORCE=1`, or delete `tikz-cache/`
and the `.fmt` files next to the document. They are only caches.

## Results

Measured on a ThinkPad (i7-3840QM, TeX Live 2026), one run each. All 15 documents
were built with `compare`, with the `cancel` problem of issue #4 fixed in the copies:
**3891 of 3891 pages were identical** at 100 DPI, as was the text.

| From scratch | Without optimizations | With them |
| --- | ---: | ---: |
| Distributed Systems (171 pages, 110 figures) | 676 s | 68 s |
| ANN and Deep Learning (604 pages, 46 figures) | 675 s | 77 s |
| Quantum Computing (585 pages, 36 figures) | 456 s | 123 s |
| Network Computing (346 pages) | 48 s | 43 s |

| Everyday builds | Distributed Systems | Network Computing |
| --- | ---: | ---: |
| Nothing changed | 0.07 s | 0.13 s |
| Text edit | 4.1 s | 8.1 s |
| Figure edit | 5.0 s | no cached figures |
| Edit that moves pages | 9.3 s | 26 s |

## Tests

```bash
cargo test --manifest-path scripts/latex-tools/Cargo.toml
bash scripts/tests/smoke.sh
bash scripts/tests/format-smoke.sh
bash scripts/tests/figure-shim-smoke.sh
bash scripts/tests/figure-scope-smoke.sh
bash scripts/tests/tikz-preamble-invalidation-smoke.sh
```

They use temporary directories, never the notes.
