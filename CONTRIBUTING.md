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

Use GNU/Linux, or Windows with WSL and a Linux distribution such as Ubuntu.
Native Windows and macOS are not tested. You need:

- **TeX Live** with pdfLaTeX, latexmk and mylatexformat. The complete installation is recommended; the notes are built with TeX Live 2026.
- **Rust 1.82 or newer**, from [rustup.rs](https://rustup.rs). The build compiles its own small helper program the first time, which takes about a minute and needs an Internet connection.
- **tex-fmt 0.5.7**, the formatter that runs when you save a file.
- **Git, Bash, GNU Make, rsync, Perl**, coreutils and util-linux (for `flock`).
- **Visual Studio Code**, the recommended editor.
- Poppler (`pdftoppm`, `pdftotext`), only to run the tests and comparisons.

On Ubuntu or Debian:

```bash
sudo apt update
sudo apt install git make rsync perl coreutils util-linux poppler-utils texlive-full latexmk
```

After installing Rust, install the formatter with the same version, because other
versions may format the files differently:

```bash
cargo install tex-fmt --version 0.5.7 --locked
tex-fmt --version
```

If the TeX Live of your distribution is too old, follow the
[official instructions](https://tug.org/texlive/) and put its programs first in
your PATH, or set `LATEX_TEXLIVE_BIN` to their directory. Some courses need
other tools, such as Inkscape for SVG images.

### 2. Compile with Visual Studio Code

1. **Open the root of the repository** (`File > Open Folder`), not the folder of a course. The build settings are in `.vscode/` and need no changes.
2. **Install the extension** [LaTeX Workshop](https://marketplace.visualstudio.com/items?itemName=James-Yu.latex-workshop) (`James-Yu.latex-workshop`). VS Code suggests it when you open the repository; otherwise search for `@recommended` in the Extensions view. With WSL, open the repository in a WSL window and install the extension there.
3. **Open a `.tex` file** of a course, either the main one (`<course>/notes/<course>.tex`) or a section.
4. **Save it** (`Ctrl+S`): the file is formatted and the document is compiled. The first build of a course is slow because it prepares the caches and draws every figure; the next ones reuse them.
5. **Open the PDF** with `Ctrl+Alt+V` (*LaTeX Workshop: View LaTeX PDF*).

These are the available commands:

| What you want | How | What it does |
| --- | --- | --- |
| Build the document | Save the file, or `Ctrl+Alt+B` | **LaTeX: build**. Complete: references, index and bibliography included. It runs only the passes that are needed. |
| See only the section you are writing | `Ctrl+Shift+P`, *Tasks: Run Task* | **LaTeX: preview this section**. The fastest one. It opens a separate PDF and needs a complete build first. |

| Rebuild the precompiled preamble | `Ctrl+Shift+P`, *LaTeX Workshop: Build with recipe* | **LaTeX: rebuild the preamble (.fmt)**, then a build. Rarely needed: see below. |
| Format a whole course | `Ctrl+Shift+P`, *LaTeX Workshop: Build with recipe* | **LaTeX: format all files of the course**. It changes many files: do not mix it with a correction. |

There is nothing to choose for the figures: changed TikZ figures are redrawn by
every build, in parallel when there are many.

The settings also add autocompletion for `\bra`, `\ket`, `\braket` and `\proj`,
hide the auxiliary files, and configure the English and Italian spell checker (VS
Code suggests its extensions too).

If a build fails, open the *Problems* panel or run *LaTeX Workshop: View LaTeX
compiler log*. Run **LaTeX: build** before you submit your changes.

> The build runs with shell escape, which TikZ needs: compile only sources you trust.

### 3. Format the sources

Saving a `.tex` file in VS Code runs `scripts/latex-format.sh`. It fixes the
indentation with tex-fmt, and writes `\( \)` as `$ $` and `\[ \]` as an `equation*`
environment. Comments and code listings are not changed.

Many files were written before the formatter, so the first save can change the
indentation of a whole file. **For a small correction, save with *File: Save
without Formatting*** (`Ctrl+K`, then `Ctrl+Shift+S`), so that the Pull Request shows
only your change.

From the terminal:

```bash
scripts/latex-format.sh quantum-computing/notes/sections/file.tex   # one file
scripts/latex-format.sh quantum-computing                           # a course
scripts/latex-format.sh .                                           # all the notes
scripts/latex-format.sh --check quantum-computing                   # only list the files to format
```

### 4. The precompiled preamble (`.fmt`)

Loading the packages takes seconds at every pass. The build does it once and saves
the result in a `.fmt` file next to the document. This works for all the courses and
needs no setup.

When you add a package or change the preamble, the next build notices it and
creates the `.fmt` again. To create it again yourself, for example after a strange
error, use the recipe **LaTeX: rebuild the preamble (.fmt)** or the terminal:

```bash
scripts/latex-build.sh format distributed-systems/notes/distributed-systems.tex
```

The `.fmt` files are only caches: you can delete them, and they must not be committed.

### 5. Compile from the terminal (optional)

```bash
scripts/latex-build.sh full distributed-systems/notes/distributed-systems.tex
scripts/latex-tools.sh preview --open distributed-systems/notes/sections/modeling/failure-model.tex
```

Do not commit caches, auxiliary files or compiled PDFs unless you are asked to.
The [build documentation](scripts/README.md) explains how the build works, its
options and its tests.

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
