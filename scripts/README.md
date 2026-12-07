# LaTeX build tooling

These scripts provide a repository-wide entry point for compiling trusted LaTeX
sources. They do not require a particular course name or a pre-existing
machine-specific cache. The optimization project is incremental: compatibility
and correctness take priority over enabling every optimization by default.

For environment setup, the recommended editor, and the normal contribution
workflow, see [CONTRIBUTING.md](../CONTRIBUTING.md). This guide describes the
build scripts, low-level optimizations, compatibility constraints and validation.

**Security:** the build uses shell escape, as required by TikZ externalization.
Only compile sources and packages you trust.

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
| LATEX_PREAMBLE | explicit (default), auto (experimental), adaptive (local calibration), off (ordinary pdfLaTeX). |
| LATEX_BENCHMARK_REPORT | Absolute path to a local version-2 benchmark report for adaptive selection. |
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

## Benchmarking and adaptive preamble selection

Precompiling a small document can be slower than ordinary pdfLaTeX because of
cache management overhead. Benchmark the actual workload before opting in to
adaptive selection.

Run the benchmark from the repository root, using a **new output directory
outside the repository**:

```bash
python3 scripts/latex-benchmark.py \
    --output "$HOME/latex-benchmark-for" \
    --document foundations-of-operations-research/notes/foundations-of-operations-research.tex
```

Omit `--document` to benchmark every discovered root; repeat the flag to select
several documents. The default runs one cold and three forced warm builds per
renderer, sequentially, with alternating order. Each renderer starts from a
separate copy of the same tracked inputs. Existing working-tree build artifacts
and the selected output PDF are not reused. The benchmark requires Poppler
(`pdftoppm` and `pdftotext`), Git and the ordinary build prerequisites.

After every pair, the runner compares all page rasters at 120 DPI (configurable
with `--dpi`), byte-identical extracted text and document-level auxiliary
checkpoints. Intermediate files under the named `tikz-cache/` directory are
reported separately because serial and staged figure workers produce different
temporary sidecars. It records timings, failures, fingerprints and comparisons
in `report.json`, with complete build logs and disposable build directories for
inspection. An incomplete build or an output mismatch cannot recommend caching.
A nonzero exit status indicates an incomplete benchmark or a document-output
mismatch; a valid recommendation to use the ordinary renderer is not an error.

The recommendation requires at least three warm measurements per renderer,
exact comparisons for every pair, no format fallback and a median warm saving
of at least 0.5 seconds and 10%. The estimated break-even point includes the
difference between the measured cold builds. Results are local to the measured
machine and TeX installation; do not treat them as universal speedups.

To use the resulting local calibration:

```bash
LATEX_PREAMBLE=adaptive \
LATEX_BENCHMARK_REPORT="$HOME/latex-benchmark-for/report.json" \
scripts/latex-build.sh full foundations-of-operations-research/notes/foundations-of-operations-research.tex
```

Use an absolute report path. Adaptive mode selects `auto` only when the report
recommends caching, its DPI is at least 120 and the document path, preamble,
recorded dependency fingerprint, toolchain, host environment and scripts still
match. Otherwise it selects `off`. An adaptive report is not an output
certification for future body edits: the normal format invalidation and
experimental replay fallback still apply. Recalibrate after changing the
preamble, dependency context, toolchain or document workload significantly.
Use the normal explicit recipe if you do not want automatic policy selection.
Format-only requests must explicitly choose `explicit` or `auto`.

Reports, build copies and logs can contain local paths; keep them outside the
repository and do not commit them. Do not run competing heavy workloads during
performance measurements. The default VS Code recipe remains unchanged.

For example, one ThinkPad/Linux TeX Live 2026 calibration produced these
median warm full-build times (three forced runs per renderer):

| Document | Ordinary | Precompiled | Local recommendation |
| --- | ---: | ---: | --- |
| Foundations of Operations Research (48 pages) | 8.892 s | 7.336 s | Cached |
| Advanced Computer Architectures formulary (2 pages) | 0.768 s | 1.468 s | Ordinary |

All four comparisons for each document matched at 120 DPI, with identical
extracted text and document-level checkpoints. These timings exclude the
adaptive selector's own fingerprint checks. They are illustrative, not
hardcoded thresholds or portable performance guarantees.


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

Run `python3 -m unittest discover -s scripts/tests -p "test_*.py"` and
`bash scripts/tests/smoke.sh` with the requirements installed. Tests use
disposable directories, not the course sources. The benchmark runner compares clean and warm builds, text extraction,
document checkpoints and page rasters. Full-corpus and SyncTeX equivalence
validation remain ongoing.

The native Quantikz box cache, incremental format updates, FastDump engine
patch, PGO/LTO builds and Memoize renderer are research prototypes. They are
not required by this public workflow and are intentionally not distributed as
machine-specific binaries or serialized snapshots. Generalizing their context
analysis, dependency invalidation and cross-document validation is the next
phase. The published baseline is not a claim that every document is already
accelerated to the same extent.
