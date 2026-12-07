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
| full | Complete latexmk convergence; normal default. |
| fast | A single edit pass when warm, or a full build when cold. Run full if references or pagination change. |
| parallel | Staged generation of named TikZ figures, followed by convergence, for compatible documents. |
| format | Rebuild a compatible precompiled preamble. |
| ensure-format | Build the preamble only if its cache is missing or stale. |

For a document without the explicit marker below, full/fast/parallel use
ordinary latexmk. Format-only commands require the marker.

## Discover compatible documents

Run `python3 scripts/latex-inventory.py` from the repository root (or add
`--json` for machine-readable output). This scans tracked LaTeX roots and
reports the explicit preamble marker, named TikZ cache hint and direct
includes. These are static hints, not a guarantee of build compatibility.

## What is accelerated?

A document with an explicit standalone `\csname endofdump\endcsname` marker
can precompile its static preamble using mylatexformat. The marker must appear
after static package declarations and before the dynamic document setup.
Do not insert it automatically into arbitrary documents without validating
the resulting PDF and references. In the current main-branch snapshot,
Distributed Systems, Quantum Computing and ANN/DL already have the marker;
other documents continue through ordinary latexmk.

The format key includes the preamble, engine/version, base format and recorded
dependencies. Local dependencies are content-hashed. External dependencies use
metadata and TeX configuration, so edits preserving metadata or new shadowing
packages may not be detected. Use a fresh cache after changes to TeX search paths
or installations. The no-op fast/parallel check conservatively hashes local
inputs, checkpoints and outputs plus recorded external input metadata.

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

## Development and validation

Run `bash scripts/tests/smoke.sh` with the requirements installed. Tests use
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
