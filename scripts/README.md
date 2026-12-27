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

### Figure workers and auxiliary files

A TikZ worker typesets the whole document, so its `\include` commands also open
the section aux files. Without isolation it can read them half-written or
truncate them while the running document, or another worker, is using them. The
build then fails, or keeps an outdated figure: TikZ stores the new checksum
before it calls the worker.

`latex-shims/pdflatex` is placed first in `PATH` only for the commands that start
figure workers, in the fast, full and default parallel builds. It gives each
worker a private output directory and publishes only the finished figure. When a
worker fails in a fast or full build, the cached PDF and checksum are removed and
the build stops with an error. All other pdfLaTeX calls are passed through. The
opt-in section and full-document isolation modes keep their own mechanisms.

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
| LATEX_FASTDUMP_BIN | Absolute path to a trusted optional FastDump pdfTeX binary (format generation only). |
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
| LATEX_ISOLATED_WORKERS=on | Experimental private full-document TikZ workers with stock discovery; serial recovery on failure. |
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

## Optional FastDump engine (experimental)

The pdfTeX INITEX format dumper coalesces free memory blocks and sorts the
resulting circular free list before writing it to disk. The original insertion
sort can take quadratic time on fragmented formats. The source-level patch
in [patches/pdftex-fastdump-2026.patch](patches/pdftex-fastdump-2026.patch)
replaces that sort with bottom-up linked-list merge sort, preserving the
canonical ascending ring and the coalescing step. It uses constant auxiliary
space and takes O(n log n) time for n free blocks. It does not change ordinary
typesetting, the format schema, or installed TeX Live files.

### Build and validate

Obtain the matching TeX Live 2026 source release from a trusted source
([TeX Live source documentation](https://tug.org/texlive/svn/)); verify the
source against its upstream release/checksum before building. The builder
takes an unpacked source tree, copies it into a new output directory and
applies the version-specific patch without fuzz. It builds pdfTeX with
the other engines disabled. A C/C++ toolchain, GNU Make, patch and standard
Linux build utilities are needed. The source and build directories can be
large; keep them outside the repository.

```bash
LATEX_FASTDUMP_JOBS=4 scripts/latex-build-fastdump.sh \
    /path/to/texlive-20260301-source "$HOME/latex-fastdump"
```

The optional executable is written to `$HOME/latex-fastdump/bin/pdftex`.
The original TeX installation remains the runtime renderer and package
provider. The build writes configuration and compilation logs, the engine
version and SHA-256 checksums of the patch and binary.

Run the included fragmented-format regression before using the executable:

```bash
python3 scripts/latex-fastdump-test.py \
    --original "$(command -v pdftex)" \
    --fastdump "$HOME/latex-fastdump/bin/pdftex" \
    --output "$HOME/latex-fastdump-validation" --boxes 8192 --runs 3
```

The test fixes the build clock, alternates the engines, verifies identical
decompressed format bytes and replays both formats using ordinary installed
pdfLaTeX, comparing extracted text and 120 DPI rasters. A different engine
version, incompatible format, or output mismatch is an error. It needs Poppler
for the output checks. A synthetic fixture is not proof of compatibility with
every document; compare real documents as well.

### Use in the shared build pipeline

```bash
LATEX_FASTDUMP_BIN="$HOME/latex-fastdump/bin/pdftex" \
LATEX_PREAMBLE=auto scripts/latex-build.sh full \
    foundations-of-operations-research/notes/foundations-of-operations-research.tex
```

Only format-generation invocations use the optional binary. The normal
pdfLaTeX engine still renders the document. The build checks the selected
engine's version against the installed engine, resolves TeX Live's package
tree using the installed tools, and fingerprints the optional binary in the
format key. A missing, incompatible or failing binary falls back to the
ordinary format generator; a failed format replay retries ordinary pdfLaTeX
in the supported build modes. An explicitly selected executable is trusted
local code: never point this variable at an untrusted binary.

FastDump is opt-in. It accelerates sorting fragmented free lists, not
package initialization, graphics generation or ordinary document rendering.
Small formats may not benefit; the largest expected gain is for incremental
updates to formats containing many cached native TeX boxes. Incremental
native-box caching is not yet a portable public feature.

### Validation on TeX Live 2026

On Linux, pdfTeX 1.40.29 was built from the 20260301 source tree.
The 2-box and 32-box fixtures and three repeated 8,192-box fixtures
produced identical decompressed format SHA-256 values with a fixed build
clock and identical text/raster output when replayed using installed
pdfLaTeX. The median dump times for the larger synthetic fixture were
0.511 s (unpatched) and 0.452 s (patched).

An additional existing research fixture updated one native Quantikz box
inside a large precompiled format. The unpatched engine took 15.26 s
and the patched engine 1.92 s, with identical decompressed format bytes.
The installed pdfLaTeX subsequently rendered all 585 pages identically
at 120 DPI, with identical extracted text. This is a single comparison
of an existing -O3 unpatched build and the portable -O2 patched build,
not a controlled compiler-flag comparison or a guarantee of document
build speedup. The fixture itself is not part of the public workflow.

The standard build smoke tests cover missing and failing optional engines.
The default renderer and editor configuration remain unchanged.


## Experimental native box format regression

The standalone fixture exercises native TeX boxes for ordinary TikZ and
Quantikz diagrams, with a circuit-only redump followed by a TikZ-only
redump that must retain the edited circuit. It generates an isolated
loader from the installed mylatexformat and the repository adapter.
Only the reserved fixture update job bypasses normal document startup.

```bash
python3 scripts/tests/native-box-format-smoke.py
python3 scripts/tests/native-box-format-smoke.py --fastdump "$HOME/latex-fastdump/bin/pdftex"
```

The test compares extracted text and 120 DPI page rasters against
ordinary pdfLaTeX; when FastDump is selected, it also compares the
decompressed format hashes with stock INITEX at each update. It needs
TikZ, Quantikz, Poppler and the installed pdfTeX toolchain.

This is a research regression, not a production caching mode. Moving
arbitrary graphics from the document body to the preamble can change
fonts, styles, counters, labels, PDF resources and layout. The fixture
does not establish eligibility, dependency invalidation, SyncTeX
equivalence or performance for real documents.

## SyncTeX navigation parity

After a benchmark completes, compare the editor navigation behavior of the
retained stock and cached builds independently of the timed compilation:

```bash
python3 scripts/synctex-check.py \
    --benchmark "$HOME/latex-benchmark-for" \
    --output "$HOME/latex-benchmark-for-synctex.json"
```

The validator requires the TeX Live `synctex` command and existing PDFs and
SyncTeX maps (plain or gzip). For a single pair, use `--pair DIRECTORY
--document MAIN.tex`, where DIRECTORY contains the two build directories
`stock/` and `cached/`.

It discovers local TeX inputs throughout both SyncTeX maps, checks that their
source bytes agree, samples eligible nonempty, noncomment lines, and compares
the complete sets of forward page/geometry results. It then samples the union
of reported PDF coordinates and compares inverse source paths, line numbers
and columns. Build-directory prefixes are normalized; geometry and source
positions must agree exactly. Missing results on both sides are counted
separately, never as successful mappings. A mismatch, a missing build or map,
a source mismatch, or no successful mappings in either direction fails the
document. When reading a benchmark report, incomplete and fallback builds
also fail validation rather than being presented as cached parity.

By default, the sample covers up to 12 lines per discovered local source and
500 distinct reverse locations per document. Set `--lines-per-file 0` and
`--reverse-points 0` for exhaustive queries over the eligible lines and
derived coordinates. The JSON report records coverage, exclusions, counts
and mismatches. Unpaired generated inputs are reported separately; preamble
lines of the main file and external package sources are outside the forward
query scope. Reverse positions come from forward results, not every possible
point on every PDF page. These are navigation regression checks, not a proof
of identical internal SyncTeX files or all possible editor interactions.

Run this after the benchmark, not concurrently with timed measurements.
The standalone validator does not change the renderer or adaptive policy.
Keep its reports outside the repository.

### Optional native SyncTeX batching

The default validator launches the installed `synctex` CLI for each query.
For large maps, parsing the same file repeatedly can dominate validation time.
An experimental native helper uses one upstream SyncTeX scanner per batch
(one forward and one reverse batch per renderer), without changing the TeX
installation or the editor integration.

Build the helper using headers and static libraries from a trusted TeX Live
source build matching the installed CLI. For example, after building the
2026 FastDump source tree with the instructions above:

```bash
src=/path/to/texlive-20260301-source/texk/web2c/synctexdir
build=/path/to/fastdump-output/build
mkdir -p "$HOME/.local/opt/synctex-batch/bin"
cc -std=c11 -O2 -Wall -Wextra -Werror -I"$src" \
    scripts/synctex-batch.c \
    "$build/texk/web2c/libsynctex.a" "$build/libs/zlib/libz.a" \
    -lm -o "$HOME/.local/opt/synctex-batch/bin/synctex-batch"
```

Validate the helper against the installed CLI on the intended document set
before relying on its results:

```bash
python3 scripts/synctex-check.py \
    --benchmark "$HOME/latex-benchmark-for" \
    --batch-helper "$HOME/.local/opt/synctex-batch/bin/synctex-batch" \
    --verify-batch --output "$HOME/latex-synctex-verified.json"
```

The verification mode compares each batch result against a fresh official
CLI invocation, including the official client's reverse-query input-name
behavior. Any discrepancy or malformed batch fails validation. After
verification, omit `--verify-batch` to measure the batch path alone; the
report records the selected backend and whether the oracle was used.
This is opt-in research tooling: a matching build and passing sampled
queries do not prove parity for arbitrary source files or query sequences.
The native helper is not required for compilation, adaptive calibration,
or normal editor navigation. No machine-specific binaries are distributed.

## Linux hardware-counter profiling

Use the standalone `pdftex-profile.py` diagnostic with a trusted, isolated
source/auxiliary snapshot and matching pdfTeX engine versions. It requires
Linux `perf` and GNU `timeout`, with user-space hardware counters available to the invoking
user; no privileged profiling is needed. It does not change kernel settings.

For example, reuse a completed FastDump validation's fragmented fixture
in a new seed directory containing only `fragmented.tex`:

```bash
python3 scripts/pdftex-profile.py \
    --seed "$HOME/latex-profile-seed" \
    --output "$HOME/latex-profile-dump" \
    --engine "stock=$(command -v pdftex)" \
    --engine "fastdump=$HOME/latex-fastdump/bin/pdftex" \
    --runs 3 -- -ini -halt-on-error -interaction=nonstopmode \
    -jobname=fragmented '&pdflatex' fragmented.tex
```

The harness alternates engine order and measures cycles/instructions,
branches/branch misses and cache references/cache misses in separate
two-event runs. Unavailable, duplicate or less than 95% scheduled events
fail the campaign rather than silently yielding misleading ratios. Each
invocation starts from an independent, content-fingerprinted copy of the
seed; timing excludes the copy. GNU timeout enforces deadlines without
polling quantization in the measured subprocess wait. A fixed source date and the installed TeX
package tree are shared by all engines. Use `--cpu N` to restrict the
workload to an available logical CPU if appropriate. This does not isolate
its SMT sibling or reserve the CPU.

The report includes raw counters, elapsed times, engine and seed hashes,
median ratios, raw `perf.data` samples and text hotspot reports. Symbolized
source-built executables provide much more informative hotspots than
stripped distribution binaries. The harness is diagnostic, not an
equivalence test or adaptive calibration. Compare format bytes and rendered
output independently before accepting a code change; use matching source,
compiler flags and libraries to isolate the effect of a patch. Run final
measurements without unrelated workloads. Only use trusted engines and
documents, especially when passing shell-escape arguments.

## Format codec replay experiments

The standalone `pdftex-format-codec.py` benchmark investigates the trade-off
between format file size and warm format loading. It losslessly re-encodes
an existing gzip-compressed pdfTeX format at different compression levels
and compares replay using the same installed engine. It does not patch
pdfTeX or change an installed or cached format.

```bash
python3 scripts/pdftex-format-codec.py \
    --seed "$HOME/latex-codec-seed" \
    --format "$HOME/latex-format-original.fmt" \
    --document replay.tex \
    --output "$HOME/latex-codec-results" \
    --levels 0 1 3 6 --runs 5
```

The seed must contain a trusted replay source compatible with the supplied
format, together with all of its local dependencies. For a real preamble
format, use an isolated copy of the corresponding document with a small
body; do not edit the source used by an active benchmark. Use a new output
directory outside the seed and repository. The command needs pdfTeX,
Poppler and GNU timeout.

Each variant must decompress to the original format's SHA-256 digest.
Every timed replay uses an independent, content-fingerprinted seed copy and
the same job name and source date. The tool compares extracted text and
120 DPI rasters with the original format's replay and records encoded sizes,
offline encoding cost and median replay time. Encoding and seed copying
are outside the replay timing. Level zero is still a valid gzip container,
but stores uncompressed data and can require substantially more space.
This is a format-loading experiment, not evidence that native dump
generation or whole-document compilation is accelerated. Compare native
writer variants and full-document output independently before selecting a
production format policy. Keep all generated formats and reports local.

## Experimental full-document worker isolation

A parallel stock TikZ externalization can fail when workers read and write
the same document-level Hyperref bookmark file (`.out`) and other
auxiliary files. The AN2DL notes reproduced truncated `\@@BOOKMARK`
arguments in three concurrent workers. The fallback to serial generation
completed, but eliminated much of the intended cold-build speedup.

`pdftex-isolated-workers.py` is a standalone research adapter for a
disposable discovery stage containing the ordinary TikZ `.figlist` and
`.makefile` files. It does not modify the main renderer or the document's
source. After trusted stock discovery (external mode list and make):

```bash
cd /path/to/disposable-discovery-stage
python3 /path/to/repository/scripts/pdftex-isolated-workers.py prepare MAIN_STEM
make -j6 -f .pdftex-isolated-workers/workers.makefile allimages
```

Only the exact supported named-figure command convention is rewritten.
The adapter copies the discovery state into an immutable snapshot, then
gives each worker its own directory at the original relative depth. No
hardlinks are used for writable files. Workers publish only their requested
PDF and sidecars after successful generation; discovery owns the figure
hashes. Unsupported recipes, symlinks, and nonempty dependency files
require fallback to the ordinary path. The whole stage must be discarded
if any worker fails. The adapter does not publish to the original document
directory. Retain its logs for diagnosis and compare every generated figure
and the converged document against a stock build before enabling the mode.

### Opt-in renderer integration

The cached renderer can now use the same isolation mechanism directly:

```bash
LATEX_PREAMBLE=auto LATEX_ISOLATED_WORKERS=on LATEX_JOBS=6 \
    scripts/latex-build.sh parallel artificial-neural-networks-and-deep-learning/notes/artificial-neural-networks-and-deep-learning.tex
```

This flag is off by default and only affects the cached renderer's staged
named-figure generation. It requires stock discovery and cannot be combined
with the specialized worker format or section workers. Explicit tuning
bypasses the unchanged-build shortcut. Unsupported stages fall back to
serial stock generation; on a failed isolated worker, the entire figure
cache is restored to the discovery snapshot before serial recovery.
No private auxiliary files are copied to the source directory. The helper
is included in the benchmark/adaptive tool fingerprints. Existing adaptive
reports must be recalibrated after this change.

The standalone AN2DL validation compared all 46 figure PDFs and all 604
pages against an ordinary build, with identical rasters, extracted text and
main document checkpoints. Worker-local auxiliary files intentionally differ
or are absent. The integration smoke test also exercises a forced partial
worker failure and verifies identical output after serial recovery. The mode
remains experimental pending full end-to-end timings and cross-document
validation.

### Independent worker performance comparisons

Use the separate benchmark to compare stock, default staged and isolated
cached rendering from identical tracked-source snapshots:

```bash
python3 scripts/pdftex-worker-benchmark.py \
    --document artificial-neural-networks-and-deep-learning/notes/artificial-neural-networks-and-deep-learning.tex \
    --output "$HOME/latex-worker-comparison" --jobs 6 --runs 1 --warm-runs 1
```

Cold trials start from independent copies without generated caches. Warm
trials force the regular full build; they do not simulate an edit. Every
pair must agree on all page rasters, extracted text and main checkpoints.
The report distinguishes successful isolation from serial recovery and
rejects cold trials that did not actually execute isolation. Increase
`--runs` for repeated cold measurements and run without unrelated load
before interpreting timings. These experimental reports are not accepted
by adaptive calibration.

## Experimental GCC LTO builds

Build a source-matched stock or FastDump engine with GCC link-time
optimization without replacing the installed TeX distribution:

```bash
LATEX_LTO_JOBS=3 LATEX_LTO_LINK_JOBS=2 \
    bash scripts/pdftex-build-lto.sh /path/to/texlive-20260301-source \
    "$HOME/latex-fastdump-lto" fastdump
```

The recipe pins the supported pdfTeX WEB source fingerprint, uses the same
base optimization level as the reference build, and enables GCC LTO with
plugin-aware archive tools. Fat LTO objects preserve native object bytes
needed by configure probes such as Cairo's floating-point word ordering.
The build records compiler flags, hashes, object sections and the actual
LTO link invocation. The local binary is experimental until format
equivalence, incremental box replay and hardware-profile comparisons pass.
LTO build time and build-directory storage are not runtime speedups.
PGO is a separate experiment that needs a representative training workload
and an independent holdout workload.

## Experimental GCC PGO builds

The core-only PGO experiment starts from the same isolated FastDump
reference recipe and recompiles the generated `pdftex0.c` and
`pdftexini.c` translation units. All other objects and linked libraries
remain unchanged. This isolates PGO from LTO, architecture-specific flags
and library changes. GCC generates profiles using a training manifest,
then recompiles the same object paths with profile feedback.

Create a local training manifest (paths must be absolute):

```json
{
  "workloads": [
    {
      "name": "format-dump",
      "seed": "/path/to/fragmented-seed",
      "args": ["-ini", "-halt-on-error", "-interaction=nonstopmode",
               "-jobname=fragmented", "&pdflatex", "fragmented.tex"],
      "repeat": 2
    },
    {
      "name": "document-replay",
      "seed": "/path/to/trusted-document-snapshot",
      "args": ["-fmt=pdflatex", "-halt-on-error",
               "-interaction=nonstopmode", "main.tex"],
      "repeat": 2
    }
  ]
}
```

```bash
LATEX_PGO_JOBS=3 bash scripts/pdftex-build-pgo.sh \
    /path/to/texlive-20260301-source "$HOME/latex-fastdump-pgo" \
    /path/to/training.json
```

The driver uses a fresh fingerprinted seed copy for each invocation, with
fixed source date and the installed TeX package tree. It retains logs,
manifest hashes, GCC profile checksums, and both reference and instrumented
binaries. Both generated core units must have profile data; missing or
incompatible profiles are fatal compiler diagnostics. The final binary
must not retain gcov instrumentation. Use trusted engines, inputs and
arguments only, particularly for shell-escape workloads.

The experiment needs a representative mix of INITEX and ordinary/cached
rendering. Do not select training examples using holdout performance.
Use independent format fixtures and real documents excluded from the
training manifest for format, raster, text, checkpoint and navigation
validation. Compare the optimized binary against the reference binary
under the same local TeX installation and without other timed workloads.
This recipe is experimental; it is not evidence that PGO improves runtime
or preserves all outputs until the independent validation completes.

## Scaling native box redumps

The controlled `pdftex-box-benchmark.py` experiment extends the two-box
native format regression to up to 128 explicit TikZ/Quantikz boxes. It
generates stable letter-only TeX control sequence names, performs a
sequence of single or batched edits, and compares ordinary rendering,
complete format regeneration and chained incremental redumps.

```bash
python3 scripts/pdftex-box-benchmark.py \
    --output "$HOME/latex-box-chain" --boxes 32 --edits 1 4 16 32 \
    --fastdump "$HOME/latex-fastdump/bin/pdftex"
```

Every step compares extracted text and all page rasters at 120 DPI.
For each incremental update, the optional FastDump engine must produce
the same decompressed format SHA-256 as stock INITEX. Unchanged boxes
are not recreated during a redump; subsequent updates start from the
previous successfully validated format. The report retains individual
dump/replay times, total times, format sizes, and engine/tool fingerprints.
Use a new local output directory for each run.

The initial X58 diagnostic on 32 synthetic diagrams measured 0.958 s for
a single-box incremental update plus replay, versus 1.947 s for ordinary
rendering. Editing all 32 boxes reversed the result (2.673 s incremental
versus 1.932 s ordinary). These are individual diagnostic observations
while another benchmark was active, not calibrated policy thresholds.
The incremental path is not a generally safe transformation of arbitrary
TeX input. Eligibility, dependency tracking, context changes and SyncTeX
equivalence must be independently established before production use.

## Explicit native box dependency planning

`pdftex-box-deps.py` is a standalone research planner for explicitly
declared, previously validated native box workloads. It neither parses
arbitrary TeX nor transforms a document or writes a format. A local
manifest declares shared format inputs, box-local source/resource files,
and dependencies between boxes:

```json
{
  "version": 1,
  "context_sha256": "<64 lowercase hexadecimal digits>",
  "shared": ["preamble.tex", "styles.tex"],
  "boxes": {
    "diagramA": {
      "source": "figures/a.tex",
      "inputs": ["images/data.pdf"],
      "depends_on": []
    },
    "diagramB": {
      "source": "figures/b.tex",
      "inputs": [],
      "depends_on": ["diagramA"]
    }
  }
}
```

All file paths are relative to the declared root. The caller must supply
a trusted context fingerprint incorporating the format, engine, package
environment, and relevant execution context. Shared inputs include
definitions evaluated when the format is generated. A box-local input
must be safe to reread while regenerating the box from the existing
format; a change to definitions already loaded in the format is shared,
not local. Dependencies are explicit, not inferred. Every undeclared
context change or input is outside this research model.

Capture a state only after independently validating the corresponding
format and its rendered output, then compare against a changed workload:

```bash
python3 scripts/pdftex-box-deps.py capture --root /path/to/fixture \
    --manifest /path/to/manifest.json --state /path/to/validated-state.json
python3 scripts/pdftex-box-deps.py plan --root /path/to/fixture \
    --manifest /path/to/manifest.json --state /path/to/validated-state.json
```

The planner hashes file contents, rejects symlinks, missing files,
unstable snapshots and cyclic or incomplete graphs, and returns one of:

- `reuse`: no declared dependency changed;
- `update`: a local source/resource changed; regenerate affected boxes
  and their transitive dependents in topological order;
- `rebuild`: shared inputs, declared context or topology changed;
- `ordinary`: invalid/unavailable inputs or snapshot (nonzero exit).

A plan is advisory, not authorization to skip rendering. It does not
verify the cached format's identity or SyncTeX behavior, discover hidden
dependencies, establish eligibility, or atomically bind a snapshot to
a successfully published format. These are prerequisites for any
production integration. The default renderer is unchanged.

Run the real context counterexamples with:

```bash
python3 scripts/tests/native-box-context-smoke.py
```

The independent fixed-label diagram is equivalent. Redefining a macro
or changing a counter in the document body changes extracted text and
rasters; changing the font size or TikZ style changes rasters even when
extracted text is identical. These expected counterexamples demonstrate
why unchanged figure text alone cannot establish safe native box reuse.

## Native box recorder audits

Use `pdftex-box-recorder.py` to audit actual pdfTeX file reads against
an explicit native-box dependency manifest. Generate recorder traces
with `-recorder` during both the initial INITEX dump and every redump.
The audit works on trusted disposable stages and requires the recorded
working directory to match the supplied root.

```bash
python3 scripts/pdftex-box-recorder.py --root /path/to/stage \
    --manifest /path/to/manifest.json --trace /path/to/stage/base.fls \
    --phase dump --generated loader.ltx \
    --external-root /path/to/texlive/2026 --output /path/to/dump-audit.json

python3 scripts/pdftex-box-recorder.py --root /path/to/stage \
    --manifest /path/to/manifest.json --trace /path/to/stage/update.fls \
    --phase update --box diagramA --generated base.fmt \
    --generated update.tex --external-root /path/to/texlive/2026 \
    --prior /path/to/dump-audit.json --output /path/to/update-audit.json
```

Generated input names must match the actual trace and be separate from
all declared source dependencies. The example assumes that the loader
and update program are generated artifacts and that every source
dependency read by these programs is declared separately. A generated
program embedding source text still needs its own provenance validation.
Only explicitly selected external installation roots are accepted.
The audit hashes observed inputs, including package and font contents,
rather than relying on modification times. Unknown reads, missing files,
symlinks, overlapping reads/writes and outputs outside the stage are
rejected. For an update, the audit uses the union of the selected boxes'
declared inputs and shared inputs. It does not infer a per-box attribution
from a multi-box trace.

Initial dump observations must not be discarded during redumps. The
format already contains previously loaded definitions, so the recorder
does not list those files again. The update audit verifies and retains
the previously observed external input fingerprints and adds new
observations. The X58 probe retained 128 distinct external inputs
across a native box redump that also read a local TeX resource. Removing
the resource from the declaration caused a real audit rejection.

Recorder observations are a lower bound, not a proof of dependency
completeness. The recorder cannot certify macro/context independence,
observe arbitrary shell-escape child reads, attribute each read to a
specific box, or guarantee that a file was unchanged throughout TeX
execution. Use immutable input snapshots and independently validated
context fingerprints. Prior reports are trusted local data and must
eventually be bound to the exact validated format and manifest in a
transactional cache entry. The current audit alone must not authorize
format reuse or replace the ordinary renderer.

## Transactional native box format store

The standalone `pdftex-box-store.py` research store binds an explicitly
validated native-box format to its dependency snapshot, recorder audit,
engine fingerprint and validation receipt. It is not connected to the
default renderer and does not discover or certify box eligibility.

Each content-addressed generation contains:

```text
cache/
  current
  lock
  entries/<generation-sha256>/
    format.fmt
    snapshot.json
    audit.json
    validation.json
    entry.json
```

A trusted build/validation caller supplies the actual artifacts and a
version-1 JSON validation receipt containing `format_sha256`,
`snapshot_sha256`, `audit_sha256`, `engine_sha256`, `dpi`, `pages`,
`raster_exact`, `text_exact` and `checkpoints_exact`. The receipt must
bind exact file bytes, establish a nonempty page comparison at 120 DPI
or higher and affirm all three equivalence checks. It is a trusted
caller attestation, not a signature or independent proof of rendering.
The store verifies the compressed stream, snapshot consistency, audit
coverage and observed external input hashes.

```bash
python3 scripts/pdftex-box-store.py --cache /path/to/cache publish \
    --expected none --format /path/to/base.fmt \
    --snapshot /path/to/snapshot.json --audit /path/to/audit.json \
    --validation /path/to/validation.json --engine /absolute/path/to/pdftex

python3 scripts/pdftex-box-store.py --cache /path/to/cache plan \
    --root /path/to/workload --manifest /path/to/manifest.json \
    --engine /absolute/path/to/pdftex
```

For later publications, supply the observed current generation rather
than `none`. An incremental audit must cover exactly the planned dirty
boxes, record the exact parent's format hash and retain all previously
observed external dependencies. A changed engine or context requires
a fresh dump. Corrupt or incomplete entries fail closed.

The Linux local-filesystem implementation serializes writers with
`flock`, stages and synchronizes every artifact and commits the
`current` pointer with atomic rename. Readers see a complete old or new
generation. A failed operation before pointer replacement leaves the
previous generation selected; an error after replacement may already
have committed, so inspect the pointer before retrying. Previous
generations and unreferenced completed entries are retained; there is
no automatic garbage collection or rollback selection. Do not edit
cache files in place. The protocol is intended for cooperative local
processes, not untrusted writers or distributed/network filesystems.

The real two-box regression exercises initial publication, one-box
incremental redump, ordinary/replay text, raster and auxiliary
comparison, parent retention and unchanged dependency planning:

```bash
python3 scripts/tests/native-box-store-smoke.py
```

Additional unit tests cover stale and concurrent writers, corruption,
mismatched receipts, wrong parents and injected pre-commit failures.
The store does not guarantee atomicity between external source edits
and TeX execution or establish SyncTeX equivalence. A production caller
must use immutable inputs, bind receipts to actual validation runs,
and handle context eligibility and recovery before enabling reuse.

## Native box candidate inventory and navigation gate

`pdftex-box-inventory.py` scans tracked TeX files without executing or
rewriting them. It reports source locations and SHA-256 fingerprints of
lexically recognized TikZ/Quantikz environments and flags unreviewed
commands, file reads, dynamic state, layout dependencies, nested
environments and nearby context changes.

```bash
python3 scripts/pdftex-box-inventory.py --output "$HOME/box-inventory.json"
```

The X58 inventory found 273 top-level figure environments in 1,102
tracked TeX files, with 119 simple research candidates and 154 requiring
review. Quantum Computing contained 159 environments, including 122
Quantikz circuits. These are lexical counts, not counts of reachable or
rendered figures. A simple candidate is not an eligibility certificate.
The scanner does not interpret expansion, conditional execution, arbitrary
category code changes, macro redefinitions, inherited TikZ keys or full
document context. Common literal-code environments and comments are
masked; unrecognized lexical constructs can still affect the inventory.

Native box replay has an additional correctness gate: SyncTeX navigation.
The research probe compares ordinary rendering with a box built during
INITEX from the same standalone circuit source:

```bash
python3 scripts/tests/native-box-synctex-probe.py \
    --output "$HOME/box-navigation-probe"
```

The probe deliberately exits nonzero when navigation differs, even if
the extracted text and 120 DPI rasters are identical. In the initial
X58 experiment, all three circuit source-line queries and all 17 inverse
positions differed. The cached replay did not contain a SyncTeX input
tag for the circuit file. The same issue was reproduced with a circuit
from the Quantum Computing scheduling section. The fixture establishes
a specific navigation regression, not a universal result for every
possible native box implementation.

Do not enable native box caching in the editor renderer until this
regression is resolved and independent full-document navigation checks
pass. The existing preamble cache and separate isolated externalization
experiments are unaffected by this native-box probe. No course source
is transformed by the inventory or the probe.

## Experimental SyncTeX tag preservation

Native box nodes can retain SyncTeX tag/line fields across INITEX
serialization, but the upstream input-tag counter and name table are
process-local. A subsequent process assigns a new tag namespace, so
cached nodes may refer to nonexistent or unrelated input names.

The research patch in `patches/pdftex-synctex-tags-experimental.patch`
exports the original tag/name table to a local sidecar and reserves
those tags on replay. The current root input uses a fresh tag and
imported input records are written through the native SyncTeX recorder
so anchor byte accounting remains consistent. The two environment
variables `HPC_SYNCTEX_EXPORT` and `HPC_SYNCTEX_IMPORT` are opt-in.
Use export for a fresh dump, import for ordinary replay, and both
with distinct files for a chained redump. Imported tags are retained
before appending newly allocated tags. These variables are intended
only for the same trusted, disposable workload directory. No production renderer sets them.

Build an isolated variant from an existing completed, trusted FastDump
build produced by the GCC reference recipe:

```bash
python3 scripts/pdftex-build-synctex-tags.py \
    --reference "$HOME/latex-fastdump" --output "$HOME/latex-synctex-tags"

python3 scripts/tests/native-box-synctex-probe.py \
    --experimental-engine "$HOME/latex-synctex-tags/pdftex" \
    --replay unhcopy --output "$HOME/latex-tag-probe"
```

The build pins the upstream SyncTeX source hash, recompiles only a
copied translation unit using the reference compiler recipe and links
a separate executable without replacing reference artifacts. It trusts
the reference build log and is not a generic TeX Live build system.
The probe supplies the selected TeX installation's configuration and
disables automatic format generation for the alternate engine.

The X58 circuit fixture produced identical text and page rasters.
Without tag preservation, none of the 423 forward result records or
17 inverse queries matched. The experimental variant restored all 17
inverse queries and 420 of 423 forward records. All three complete
forward-query result multisets still differed: one outer bounding box
per query was affected by the extra native box wrapper. The strict
navigation gate therefore still exits nonzero. These are fixture
results, not corpus-wide correctness claims.

The original `--replay copy` probe remains available to reproduce
the outer-wrapper geometry mismatch. Replaying a horizontal box with
`\unhcopy` instead of `\copy` splices its copied contents into the
surrounding list, removing the extra wrapper. Four standalone circuit
snippets extracted from the Quantum Computing notes (scheduling,
single-qubit circuits, Bernstein–Vazirani, and transversal gates)
passed all 23 forward queries (7,163 matching result records) and
125 inverse positions, with identical text and page rasters. The
fixed-label TikZ control still differed in one forward result out of
ten; unboxing is not a generally safe transformation of arbitrary TeX.

For the repeated-update regression:

```bash
python3 scripts/tests/native-box-synctex-chain.py \
    --engine "$HOME/latex-synctex-tags/pdftex" \
    --output "$HOME/latex-tag-chain"
```

The two-circuit fixture passed 28 forward queries and 124 inverse
positions across an initial dump and three successive redumps, while
the retained table grew from 124 to 130 tags. Both PDF equivalence
checks passed in all four states. Missing and malformed imports and
attempted overwrites of an existing export were rejected by the
experimental engine.

The version-2 transactional store can now bind a tag sidecar to the
exact format and validation receipt. Use the chain probe with
`--transactional` to exercise this publication protocol, or
`--surrounding` to include navigation of identical surrounding body
source. Paths remain non-relocatable, and tag history still grows with
each redump. Do not enable this patch in the editor or use untrusted
sidecar files. The controlled fixtures do not establish navigation
equivalence for arbitrary full documents. Independent full-document
validation remains necessary.
The ordinary preamble cache does not require this experiment.

## Worker scaling and incremental edit experiments

After the initial isolated worker comparison, use
`pdftex-worker-sweep.py` for fresh stock-versus-isolated builds at
specified worker counts. Each candidate receives its own tracked-source
copy; every measured output must pass the PDF raster, text, checkpoint
and sampled bidirectional SyncTeX gates. Documents without named
externalization targets may pass as ordinary cached builds, but their
report explicitly records that isolation was not exercised.

```bash
python3 scripts/pdftex-worker-sweep.py \
    --document artificial-neural-networks-and-deep-learning/notes/artificial-neural-networks-and-deep-learning.tex \
    --jobs 3 6 9 12 --runs 2 --output "$HOME/latex-worker-sweep"
```

The optional `--batch-helper` uses the independently verified native
navigation adapter; `--verify-batch` additionally checks every query
against the installed CLI. Each repetition rotates candidate counts.
A fresh stock build is shared within a repetition, so the timings are
not a fully randomized balanced design. Only completed candidates with
actual isolation and no serial recovery should influence worker-count
selection.

`pdftex-edit-benchmark.py` measures a sequence of explicit edits after
the initial cold build, without forced recompilation. A JSON manifest
contains an array of objects with `name`, `file` (relative to the
document directory), `old` and `new` strings. Each replacement must
match exactly once. The experiment applies each edit to both disposable
copies, runs normal compilation and requires equivalent PDF output and
sampled SyncTeX navigation before the next edit. The latest working
artifacts represent the last tested state; validation reports and build
logs are retained per step.

```bash
python3 scripts/pdftex-edit-benchmark.py \
    --document distributed-systems/notes/distributed-systems.tex \
    --manifest /path/to/edits.json --jobs 6 --output "$HOME/latex-edits"
```

Neither experimental report is an adaptive calibration. Worker-count
selection should use repeated successful measurements and account for
available memory. No course source is modified.

The FastDump build recipe also accepts the explicit research setting
`LATEX_FASTDUMP_CODEC=0` for uncompressed gzip format streams, with
source-hash verification; level one remains the default. The same
setting is inherited by the isolated PGO reference recipe, enabling
combined codec/PGO experiments without changing installed engines.
Validate format compatibility, size, replay, and real document outputs
before choosing this variant.

## Full-pipeline native engine experiments and worker budgeting

The experimental engine wrapper creates stable local `pdftex` and
`pdflatex` launchers from a trusted compatible engine. Unlike
`LATEX_FASTDUMP_BIN`, which affects only INITEX generation, these wrappers
route all normal engine calls, including discovery, externalization and
replay, through the chosen executable. They pin the selected TeX
installation, disable automatic format generation, and check the binary
SHA-256 before invocation. They do not replace the installed TeX Live
executables.

```bash
python3 scripts/latex-engine-wrapper.py --engine /absolute/path/to/pdftex \
    --output "$HOME/latex-engine-wrappers"
# Keep the normal TeX Live utilities on PATH.
LATEX_TEXLIVE_BIN="$HOME/latex-engine-wrappers" LATEX_PREAMBLE=auto \
    LATEX_ISOLATED_WORKERS=on LATEX_JOBS=auto LATEX_FIGURE_PREFLIGHT=on \
    scripts/latex-build.sh full main.tex
```

A version match alone does not establish full compatibility. The sweep
option `--candidate-wrapper` retains ordinary stock reference builds
and verifies the independently selected candidate's exact PDF and
sampled navigation. The wrapper's binary hash is checked throughout the
experiment. The wrapper is intentionally opt-in, not an installed
system tool or an adaptive-policy decision.

`LATEX_JOBS=auto` explicitly requests all available logical CPUs,
bounded by an estimated 512 MiB per worker and a 1 GiB memory reserve.
The Linux helper also considers cgroup v2 memory limits. This is a
conservative heuristic, not a hard memory cap; real TeX peak memory
can exceed the estimate. The existing default is unchanged.
With isolated workers and explicit `LATEX_FIGURE_PREFLIGHT=on`, both
fast and full builds can route two or more lexically detected edited
figures through stock discovery and private workers. The hint is never
used to authorize cache reuse or skip actual PGF dependency checking.

The preamble invalidation smoke test demonstrates why comparing only
against incremental stock output can be misleading: editing a macro
used by an externalized figure leaves the stock incremental image
obsolete, while the cached renderer matches a fresh stock build.
Keep conservative invalidation until a verified dependency model can
prove that individual figures are independent of the changed context.

```bash
bash scripts/tests/tikz-preamble-invalidation-smoke.sh
bash scripts/tests/isolated-preflight-smoke.sh
```

## Tagged transactional native box generations

Version-1 cache entries remain readable. The optional version-2
publication adds an immutable `synctex.tags` artifact and requires a
version-2 validation receipt containing the existing receipt fields
plus `tags_sha256`, `parent_tags_sha256` (null for a fresh dump),
`navigation_exact`, `forward_queries`, and `reverse_queries`.
Both query counts must be positive and navigation equivalence must be
affirmed by the trusted validation caller. This is a local attestation,
not independent proof of the claimed validation.

Pass `--tags /path/to/sidecar` when publishing with
`pdftex-box-store.py`. The store checks sequential tag identifiers,
sidecar integrity, the exact parent table fingerprint and append-only
inheritance during redumps. The native sidecar is read outside TeX's
recorder, so the caller must explicitly bind the import to its receipt.
Never reuse the format independently of its returned `tags` path.
A protocol change requires a fresh dump. New incremental updates
require a fresh dump when the inherited table reaches 90,000 tags
(a conservative headroom policy below the engine's 100,000-tag limit).
This threshold does not guarantee that any arbitrary next redump fits;
the native engine and store still reject oversized tables.

```bash
python3 scripts/tests/native-box-synctex-chain.py \
    --engine "$HOME/latex-synctex-tags/pdftex" \
    --transactional --output "$HOME/latex-tagged-chain"
```

The regression publishes four actual format generations after
INITEX recorder audit, ordinary/replay text, raster, auxiliary and
navigation equivalence checks. It imports the exact committed parent
format and tag table for each subsequent redump. An optional
`--circuits FIRST SECOND --surrounding` probe accepts two trusted
standalone Quantikz snippets with unique H and A gates respectively
and tests navigation in the shared surrounding body source as well.
The X58 runs passed 28 forward/124 inverse queries on the original
two-box fixture and 52 forward/176 inverse queries on two real
Quantum Computing circuit snippets with surrounding text. These
are reduced-document correctness experiments, not full-course or
calibrated performance results. The normal renderer remains unchanged.

## Native-box full-document research probe

`pdftex-native-document-probe.py` uses a previously converged trusted
benchmark snapshot, checks all tracked source files against the
repository, and creates independent stock and cached working copies.
It accepts one explicitly selected, lexically simple unnamed Quantikz
environment occupying complete source lines. The padded dump input
has the original file name and line numbers. The replay input retains
the original line count, replacing only the selected environment.
The complete original main preamble is restored before replay.
All generated and transformed files are confined to the diagnostic
output directory.

```bash
python3 scripts/pdftex-native-document-probe.py \
    --document quantum-computing/notes/quantum-computing.tex \
    --seed /path/to/validated/converged/quantum-computing \
    --source sections/transpiling/quantum-transpiling/scheduling.tex \
    --lines 12:14 --engine /path/to/experimental/tag-engine \
    --batch-helper /path/to/synctex-batch \
    --output "$HOME/latex-native-document-probe"
```

The probe measures one warm engine pass from the same existing TikZ
cache and converged checkpoint state, plus the independent native dump.
It is not a full latexmk convergence benchmark and it does not certify
other circuits. It verifies all page rasters at 120 DPI, extracted
text, checkpoints and sampled bidirectional navigation, with mandatory
forward queries for the selected original circuit lines. The explicitly
transformed source is accepted only with its exact stock/replay hashes
and unchanged line count. The ordinary navigation checker still
requires identical source bytes. No navigation differences are
suppressed.

The original and transformed circuit, dump source, engine and source
fingerprints, build logs, output comparisons and navigation mismatch
details are retained. The native format is diagnostic only; the probe
does not publish it to the transactional store or change the editor
renderer. Context differences and repeated source input names can
prevent equivalence even when isolated snippets have passed.

The first full Quantum Computing experiment on X58 produced 585/585
matching page rasters, identical extracted text, and identical
checkpoints. The warm engine passes took 47.78 s (stock) and 50.69 s
(native replay), with a 2.42 s format dump. These are single diagnostic
observations with different engine builds, not a performance
recommendation. The navigation gate failed: 324 exact forward queries,
20 jointly empty queries, three forward mismatches (the main source
and two circuit lines), and 100 exact sampled reverse queries.
A targeted follow-up also matched all 17 inverse positions for the
selected circuit. The two circuit-line queries returned 141 stock
records each but only one nonmatching replay record each, confirmed
against the installed CLI. The replay map contained duplicate input
names for the main source and the selected section. This identifies
a shared-source tag namespace problem that must be resolved before
native-box eligibility can be extended to full course documents.

## Development and validation

Run `python3 -m unittest discover -s scripts/tests -p "test_*.py"` and
`bash scripts/tests/smoke.sh` and `bash scripts/tests/figure-shim-smoke.sh` with the requirements installed. Tests use
disposable directories, not the course sources. The benchmark runner compares clean and warm builds, text extraction,
document checkpoints and page rasters. Full-corpus and SyncTeX equivalence
validation remain ongoing.

The native Quantikz box cache, incremental format updates, PGO/LTO builds
and Memoize renderer are research prototypes. FastDump is separately available
as an experimental source patch and optional local build. They are
not required by this public workflow and are intentionally not distributed as
machine-specific binaries or serialized snapshots. Generalizing their context
analysis, dependency invalidation and cross-document validation is the next
phase. The published baseline is not a claim that every document is already
accelerated to the same extent.
