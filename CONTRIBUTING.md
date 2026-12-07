# Contributing to HPC Engineering PoliMI - University Notes

First off, thank you for taking the time to explore this repository and for considering a contribution!

These notes are maintained to support my learning during the Master's Degree in [High Performance Computing Engineering](https://masterhpc.polimi.it/) at Politecnico di Milano. I share them openly and freely with the hope that they might be helpful to fellow students at PoliMI, students at other universities, or anyone curious about HPC and related subjects.

---

## Scope of Contributions

### What is not accepted (and why)

> **I do not accept Pull Requests that add brand new courses, external projects, or unrelated materials.**

The reason is simple: **these are my personal university notes**, reflecting my own academic curriculum, learning progression, and personal study approach. This repository is not meant to be a crowdsourced, general-purpose university wiki. Keeping the scope strictly tied to courses I personally attend ensures consistency in style, notation, and quality.

> **Want to add or write notes for other courses?**
> You are very welcome to **fork this repository** and add your own courses. If you maintain a fork with high-quality notes for other PoliMI (or university) courses, feel free to open an issue or reach out—I will gladly add a link or reference to your project in the main [`README.md`](README.md) so other students can find and benefit from it.

---

### What is welcome and appreciated

Any contribution that improves the quality, correctness, and readability of the existing notes is warmly welcome. Specifically:

- **Mathematical and Content Corrections**: Fixing incorrect formulas, flawed mathematical derivations, wrong definitions, or errors in logic.
- **Typos and Grammar**: Correcting typos, spelling mistakes, punctuation, or grammatical slips (most courses are in English; *Calcolo Numerico* is in Italian).
- **Explanations and Clarifications**: Rewording unclear, ambiguous, or overly dense paragraphs, or filling in missing intermediate algebraic or conceptual steps.
- **LaTeX Formatting and Build Fixes**: Resolving compilation errors or warnings, fixing broken cross-references (`\ref`, `\cite`), resolving bad table or page breaks, or fixing TikZ or Quantikz diagrams.
- **Website and Output Issues**: Fixing broken links, formatting glitches, or styling on the [GitHub Pages website](https://polimi-hpc-e-notes-projects-andrevale69.github.io/HPC-E-PoliMI-university-notes/).

---

## Credits and Recognition

Your time and effort deserve recognition.

Contributors who submit accepted fixes, clarifications, or enhancements will be gratefully credited:
- Mentioned in the **Credits / Acknowledgments** section of the specific course note document (`.tex` / PDF), and/or
- Highlighted in the repository release notes and contributors list.

---

## Development Environment

### 1. Install the prerequisites

We recommend GNU/Linux, or Windows Subsystem for Linux (WSL) with a Linux
distribution such as Ubuntu. The shared build scripts are validated on Linux;
native Windows and macOS are not currently validated.

Install the following tools:

- Git, Bash, Python 3.11 or newer, GNU coreutils, util-linux (for `flock`), rsync and GNU Make.
- TeX Live, including pdfLaTeX, latexmk, mylatexformat and the packages and fonts used by the notes. A complete TeX Live installation is recommended; the build tooling is tested with TeX Live 2026.
- Visual Studio Code (recommended editor).
- Poppler utilities for PDF inspection and regression tests (optional), and xdg-open with a PDF viewer for external section previews (optional).

For Ubuntu or Debian, install these packages using your system package manager
with administrator privileges:

```bash
apt update
apt install git bash python3 coreutils util-linux rsync make \
    texlive-full latexmk poppler-utils
```

Distribution-provided TeX Live versions vary. If you need a newer release,
follow the [official TeX Live installation instructions](https://tug.org/texlive/)
and make sure its executable directory appears on your PATH before any older
TeX installation. You can also set `LATEX_TEXLIVE_BIN` to that directory.

Check your environment before building:

```bash
python3 --version
pdflatex --version
latexmk --version
kpsewhich mylatexformat.ltx
```

Python must be at least version 3.11, and the last command should return the
path to the installed loader. Some courses may require additional external
tools, such as Inkscape for SVG conversion; install them if the relevant
document requires them. Use a consistent TeX installation for all build passes.

### 2. Configure Visual Studio Code

Install [Visual Studio Code](https://code.visualstudio.com/) and the
[LaTeX Workshop](https://marketplace.visualstudio.com/items?itemName=James-Yu.latex-workshop)
extension (`James-Yu.latex-workshop`). The extension is already recommended
in the repository's shared configuration.

If using WSL, install the [WSL extension](https://marketplace.visualstudio.com/items?itemName=ms-vscode-remote.remote-wsl),
open the repository in a WSL workspace and install LaTeX Workshop in that
workspace. The Linux TeX installation and scripts must be accessible there.

Open the root of your cloned repository in VS Code, not an individual course
folder. The versioned `.vscode/` configuration supplies the build recipes and
enables automatic compilation on save. No personal workspace paths are needed.

Open a course's main LaTeX file, normally
`<course>/notes/<course>.tex`, or a section recognized by LaTeX Workshop,
and save it. The default **LaTeX: full (cached)** recipe performs complete
reference, bibliography and index convergence, or reuses a verified unchanged
result. Use **LaTeX Workshop: View LaTeX PDF** from the Command Palette to
open the generated PDF.

To select another recipe, use **LaTeX Workshop: Build with recipe**. The fast
edit pass and parallel TikZ recipe are optional; automatic preamble detection
is still experimental. Use the full recipe before submitting changes.

### 3. Build from the terminal (optional)

You can also compile without VS Code. From the repository root, for example:

```bash
scripts/latex-build.sh full distributed-systems/notes/distributed-systems.tex
```

Only build trusted sources: the shared scripts enable shell escape for TikZ.
Do not commit generated formats, auxiliary files, caches or compiled course
PDFs unless explicitly requested.

For advanced build options, cache internals, dependency tracking, experimental
optimizations, benchmark results and regression tests, see the
[build tooling documentation](scripts/README.md).

---

## Contribution Workflow

To keep the development organized and prevent duplicate work, please follow these steps:

### 1. Open an Issue First

Before writing code or opening a Pull Request, **always open an issue** using one of the available issue templates in [`.github/ISSUE_TEMPLATE`](.github/ISSUE_TEMPLATE):

| Template | Description |
| --- | --- |
| **[Content correction](.github/ISSUE_TEMPLATE/content-correction.yml)** | Report wrong formulas, typos, incorrect definitions, or errors in explanations |
| **[LaTeX build / formatting](.github/ISSUE_TEMPLATE/latex-build-formatting.yml)** | Report compilation errors, bad layout, broken refs/citations, or diagram issues |
| **[Unclear explanation](.github/ISSUE_TEMPLATE/unclear-explanation.yml)** | Point out confusing explanations or suggest clearer rewordings |
| **[Missing content](.github/ISSUE_TEMPLATE/missing-content.yml)** | Point out a missing topic, example, or exercise *within an existing course* |
| **[Website / PDF output](.github/ISSUE_TEMPLATE/website-pdf-output.yml)** | Report rendering or visual problems on the website or generated PDF |

Discussing the proposed change in an issue first allows us to align on the fix before you spend time implementing it.

---

### 2. Make Your Changes

1. **Fork** the repository and clone your fork locally.
2. Create a focused feature branch from `main`:
   ```bash
   git checkout -b fix/quantum-bell-state-typo
   ```
3. Keep changes minimal, clean, and focused on the issue being addressed.
4. If editing LaTeX files:
   - Ensure the document compiles cleanly without errors or new warnings.
   - Maintain the existing formatting conventions (indentation, environment usage).
   - *Note on compiled PDFs:* Please **do not commit compiled `.pdf` files** in your PR unless explicitly requested. Binary files bloat git history and create merge conflicts; official PDFs are rebuilt and published upon release.

---

### 3. Follow Conventional Commits

This repository enforces the **[Conventional Commits v1.0.0](https://www.conventionalcommits.org/en/v1.0.0/)** specification.

#### Format:
```text
<type>(<scope>): <imperative summary>

[optional body explaining what changed and why]
```

#### Common Types:
- `fix`: Bug, typo, or formula correction in the notes.
- `feat`: Addition of a clarification, new diagram, or missing section in an existing course.
- `docs`: Documentation changes outside the course notes (e.g., `README.md`, `CONTRIBUTING.md`).
- `build` / `ci`: Changes affecting build scripts, formatting tools, or GitHub Actions.
- `chore`: Maintenance tasks that do not alter the note content.

#### Course Scopes:
When modifying a course directory, use its established scope:

| Course Directory | Conventional Commit Scope |
| --- | --- |
| `advanced-computer-architectures` | `advanced-computer-architecture` |
| `advanced-methods-for-scientific-computing` | `amsc` |
| `applied-statistics` | `applied-statistics` |
| `artificial-neural-networks-and-deep-learning` | `ann-and-dl` |
| `calcolo-numerico` | `calcolo-numerico` |
| `computing-infrastructures` | `computing-infrastructures` |
| `distributed-systems` | `distributed-systems` |
| `foundations-of-operations-research` | `foundations-of-or` |
| `network-computing` | `network-computing` |
| `numerical-linear-algebra` | `numerical-linear-algebra` |
| `numerical-methods-for-partial-differential-equations` | `numerical-methods-for-pdes` |
| `parallel-computing` | `parallel-computing` |
| `quantum-computing` | `quantum-computing` |
| `quantum-physics` | `quantum-physics` |
| `software-engineering-for-hpc` | `sweng4hpc` |

*For repo-level or multi-course changes, omit the scope (e.g., `docs: update contributing guide`).*

#### Example Commit:
```text
fix(quantum-computing): correct phase factor in Simon's oracle state

Fix a sign error in equation (3.14) where the relative phase between basis
states was inverted during the Hadamard transformation.
```

#### Using an AI Coding Agent
If you use an agentic AI coding assistant (such as Antigravity, Cursor, or similar tools), you can automate this using the pre-configured skill in [`.agents/skills/conventional-commit`](.agents/skills/conventional-commit):
- It contains prompt guidelines and rules to automatically inspect staged diffs, choose the correct course scope, and draft a well-formed Conventional Commit message matching the repository standards.

---

### 4. Submit Your Pull Request

1. Push your branch to your fork.
2. Open a Pull Request targeting `main`.
3. In your PR description:
   - Link the relevant issue (e.g., `Closes #12` or `Fixes #45`).
   - Briefly summarize the changes made.
   - If relevant (e.g., math formulas, TikZ diagrams), attach a snippet or screenshot showing the rendered output.
4. Wait for review. We will discuss and merge the changes once everything looks good.

---

Thank you again for helping make these notes better for everyone!
