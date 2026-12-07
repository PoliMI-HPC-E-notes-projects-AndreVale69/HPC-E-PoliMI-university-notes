# LaTeX build tooling

These scripts provide a repository-wide entry point for compiling trusted LaTeX
sources. They do not require a particular course name or a pre-existing
machine-specific cache. The optimization project is incremental: compatibility
and correctness take priority over enabling every optimization by default.

## Requirements

- GNU/Linux (including WSL with the repository opened in a WSL workspace).
- Bash, Python 3.11 or newer, GNU coreutils, util-linux (flock), rsync, GNU Make.
- A working TeX Live installation with pdfTeX, latexmk, mylatexformat and the
  packages/fonts required by the selected document. A complete TeX Live
  installation is the simplest way to satisfy the course dependencies.
- For optional PDF previews: xdg-open and an installed PDF viewer.

Check your installation:

```bash
pdflatex --version
latexmk --version
kpsewhich mylatexformat.ltx
python3 --version
```

The tools on PATH are used by default. To choose another TeX installation, set
`LATEX_TEXLIVE_BIN` to its executable directory. Use the same distribution for
all passes. Binary formats are local artifacts, not portable between versions.

**Security:** the build uses shell escape, as required by TikZ externalization.
Only compile sources and packages you trust. Do not use this workflow for
untrusted downloaded TeX files.

## VS Code

Open the repository root as the workspace and install the recommended
**LaTeX Workshop** extension. Make sure VS Code can find your TeX installation
on PATH (or configure LATEX_TEXLIVE_BIN in its environment). Open a main
document or a section recognized by the extension and save it.

The default recipe, **LaTeX: full (cached)**, invokes the shared build script and
lets latexmk converge references, bibliography and index. Other recipes are
available via the LaTeX Workshop build-with-recipe command. The **LaTeX: preview
active section** task is optional and requires a compatible root with a
precompiled preamble, direct includes and existing auxiliary checkpoints.
Use the normal build if the active file has multiple possible owners.

No absolute workspace paths or user-specific editor settings are committed.
Native Windows and macOS are not currently validated; use Linux/WSL for now.

## Terminal usage

From the repository root:

```bash
scripts/latex-build.sh full distributed-systems/notes/distributed-systems.tex
scripts/latex-build.sh fast quantum-computing/notes/quantum-computing.tex
scripts/latex-build.sh parallel distributed-systems/notes/distributed-systems.tex
```

Pass any compatible main .tex path, not a course identifier.

| Mode | Behavior |
| --- | --- |
| full | Complete latexmk convergence or verified reuse of a converged build; normal default. |
| fast | A single edit pass when warm, or a full build when cold. Run full if references or pagination change. |
| parallel | Staged generation of named TikZ figures, followed by convergence, for compatible documents. |
| format | Rebuild a compatible precompiled preamble. |
| ensure-format | Build the preamble only if its cache is missing or stale. |

By default, documents without an explicit marker use ordinary latexmk.
Use the opt-in automatic mode below to cache an eligible marker-free preamble.

## Discover compatible documents

Run `python3 scripts/latex-inventory.py` from the repository root (or add
`--json` for machine-readable output). This scans tracked LaTeX roots and
reports the explicit preamble marker, named TikZ cache hint and direct
includes. These are static hints, not a guarantee of build compatibility.

## Automatic preamble detection (experimental)

The explicit marker remains the default. To try the same preamble cache on a
marker-free pdfLaTeX document:

```bash
LATEX_PREAMBLE=auto scripts/latex-build.sh full quantum-physics/notes/quantum-physics.tex
LATEX_PREAMBLE=auto scripts/latex-build.sh ensure-format quantum-physics/notes/quantum-physics.tex
```

Alternatively select **LaTeX: full (automatic preamble, experimental)** in
LaTeX Workshop's build-with-recipe command.

The detector requires a literal, standalone `\begin{document}` boundary
and a document class. It rejects obvious runtime primitives, non-pdfTeX
engine directives and marker-free TikZ externalization. It does not insert a
marker, modify the source or interpret arbitrary TeX macros. The underlying
mylatexformat scanner resumes at the existing document boundary. Body edits
reuse the format; preamble changes, engine changes, recorded dependency
changes and date changes invalidate it. If generation or dependency capture
fails, ordinary build modes fall back to latexmk; format-only commands report
failure. A failed automatic format replay invalidates the cache key and retries
with ordinary pdfLaTeX convergence. The fallback itself can still fail if the
source or its dependencies cannot compile normally. Use `LATEX_PREAMBLE=off LATEX_FORCE=1` for an explicit ordinary
pdfLaTeX comparison.

For preambles using imakeidx, the automatic loader replays the public
`\makeindex` initialization at document startup, after the stream primitives
have been restored. This works around the incompatible file-open delimiters
in the upstream loader. It creates a temporary adapted loader from the
installed mylatexformat source; it does not change installed packages or
course files. The original loader and adapter generator are part of the key.
An unknown loader hook fails closed.

The loader also preserves pending preamble write and color nodes in a
temporary TeX box before dumping the format. A guarded private output cycle
captures the nodes without shipping a page; the startup hook restores the
nodes, previous depth and output-cycle counter before document initialization.
This prevents deferred material from shifting a later page. Unsupported
page-builder states cause a fallback, rather than a potentially unsafe dump.

A successful format dump is not proof of output equivalence. Packages can
perform dynamic operations in the preamble and new local files can shadow
existing dependencies. Validate the output, references and navigation for
new documents before relying on this experimental mode. The Linux
`ifplatform` probe is tracked specially: only the recognized package's
job-specific, deleted `.w18` file is substituted by the actual `uname -s`
result and provider hash. All other missing recorded inputs remain errors.
The ordinary renderer remains available.

## What is accelerated?

A document with an explicit standalone `\csname endofdump\endcsname` marker
can precompile its static preamble using mylatexformat. The marker must appear
after static package declarations and before the dynamic document setup.
The opt-in mode above can use the existing begin-document boundary without
changing sources. Do not treat lexical detection as a correctness guarantee. In the current main-branch snapshot,
Distributed Systems, Quantum Computing and ANN/DL already have the marker;
other documents continue through ordinary latexmk.

The format key includes the preamble, engine/version, base format and recorded
dependencies. Local dependencies are content-hashed. External dependencies use
metadata and TeX configuration, so edits preserving metadata or new shadowing
packages may not be detected. Use a fresh cache after changes to TeX search paths
or installations. The no-op full/fast/parallel check conservatively hashes local
inputs, checkpoints and outputs plus recorded external input metadata.
A full request can reuse only a previously converged, verified result.
Fast-pass results are not sufficient for a subsequent full request.
Set `LATEX_FORCE=1` to explicitly request convergence even when unchanged.

The staged parallel renderer recognizes the existing named TikZ convention
`prefix=tikz-cache/`. It generates figures in a private sibling directory
before publishing successful figure artifacts. Failed optimized worker
attempts retry with conventional workers; a failed staged build reports an
error instead of publishing an incomplete result. Not every arbitrary TeX
externalization configuration is compatible.

Experimental (explicit opt-in; validate output before relying on them):

```bash
LATEX_DISCOVERY=fmt LATEX_WORKER_FMT=on LATEX_SECTION_WORKERS=on \
  scripts/latex-build.sh parallel distributed-systems/notes/distributed-systems.tex
```

Section-local workers support literal direct includes and uniquely resolved
local inputs; ambiguous layouts use the conventional worker path. The default
uses conservative ordinary discovery and workers. A document-specific speedup
is not guaranteed.

## Configuration

| Environment variable | Purpose |
| --- | --- |
| LATEX_PREAMBLE | explicit (default), auto (experimental), off (ordinary pdfLaTeX). |
| LATEX_TEXLIVE_BIN | Executable directory of the selected TeX distribution. |
| LATEX_JOBS | Positive parallel worker count (default: half of logical CPUs, capped at eight and bounded by available RAM). |
| LATEX_PARALLEL=off | Disable parallel generation; stale named caches still require serial regeneration. |
| LATEX_NOOP=off | Disable the verified no-op shortcut. |
| LATEX_FORCE=1 | Bypass no-op and force full latexmk when using full mode. |
| LATEX_SYNCTEX | -1 (uncompressed, default), 0 (disabled), or 1 (compressed). |
| LATEX_DISCOVERY | stock (default), fmt, or sections (experimental). |
| LATEX_WORKER_FMT=on | Opt into a specialized worker format. |
| LATEX_SECTION_WORKERS=on | Opt into isolated section workers with the specialized worker format. |
| LATEX_FIGURE_PREFLIGHT=on | Opt into preflight scheduling of multiple edited/missing figures. |

Generated formats, figure caches, logs, auxiliary files and preview outputs are
not source files. Do not commit them. For troubleshooting, use the standard
recipe, run a complete build, or remove only generated cache files after
closing any active builds. Never remove course source PDFs or source images.

## Automatic preamble validation (TeX Live 2026, Linux)

The static inventory finds 15 roots, including 12 without an explicit marker.
The current detector and loader successfully generate formats for **15/15**
roots. Format generation is not a compatibility certification.

Complete PDF comparisons against ordinary pdfLaTeX after the latest loader
changes:

| Document | Pages identical at 120 DPI | Extracted text |
| --- | ---: | --- |
| Advanced Computer Architectures formulary | 2/2 | Identical |
| Quantum Physics | 4/4 | Identical |
| Foundations of Operations Research | 48/48 | Identical |
| Computing Infrastructures | 242/242 | Identical |
| Numerical Linear Algebra | 161/161 | Identical |
| Total | 457/457 | Identical |

Computing Infrastructures explicitly loads pict2e before cancel to satisfy
the current TeX Live package dependency. The two previously failing courses
now compile and match ordinary pdfLaTeX; earlier single-page layout
differences were caused by pending preamble nodes, not missing fonts.

The earlier FOR comparison took 16.36 seconds with the ordinary renderer
and 14.77 seconds with a warm automatic format (single measurements; format
creation excluded). Small documents may become slower after format/cache
overhead. The remaining roots require complete output validation; automatic
mode is not yet the default on save.

## Development and validation

Run `python3 scripts/tests/test_fmt_deps.py` and `bash scripts/tests/smoke.sh` with the requirements installed. Tests use
disposable directories, not the course sources. A future benchmark suite will
compare clean and warm builds, text extraction, reference convergence, page
rasters and SyncTeX across the complete repository.

The native Quantikz box cache, incremental format updates, FastDump engine
patch, PGO/LTO builds and Memoize renderer are research prototypes. They are
not required by this public workflow and are intentionally not distributed as
machine-specific binaries or serialized snapshots. Generalizing their context
analysis, dependency invalidation and cross-document validation is the next
phase. The published baseline is not a claim that every document is already
accelerated to the same extent.
