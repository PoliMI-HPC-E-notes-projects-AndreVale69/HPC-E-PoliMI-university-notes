//! Tests of the helpers through their command line, in disposable directories.
use std::fs;
use std::path::{Path, PathBuf};
use std::process::Command;
use std::sync::atomic::{AtomicUsize, Ordering};

const FIGURE: &str = "\\tikzsetnextfilename{fig}\n\\begin{tikzpicture}\\node {x};\\end{tikzpicture}\n";

struct Dir(PathBuf);

impl Drop for Dir {
    fn drop(&mut self) {
        let _ = fs::remove_dir_all(&self.0);
    }
}

impl Dir {
    fn new() -> Self {
        static NEXT: AtomicUsize = AtomicUsize::new(0);
        let name = format!("latex-tools-test.{}.{}", std::process::id(), NEXT.fetch_add(1, Ordering::Relaxed));
        let dir = Dir(std::env::temp_dir().join(name));
        fs::create_dir(&dir.0).unwrap();
        dir
    }

    fn write(&self, name: &str, data: impl AsRef<[u8]>) -> PathBuf {
        let path = self.0.join(name);
        fs::create_dir_all(path.parent().unwrap()).unwrap();
        fs::write(&path, data).unwrap();
        path
    }

    fn read(&self, name: &str) -> String {
        fs::read_to_string(self.0.join(name)).unwrap()
    }

    fn run_env(&self, args: &[&str], env: &[(&str, &str)]) -> Option<String> {
        let output = Command::new(env!("CARGO_BIN_EXE_latex-tools"))
            .args(args).envs(env.iter().copied()).current_dir(&self.0).output().unwrap();
        output.status.success().then(|| String::from_utf8(output.stdout).unwrap().trim_end().to_owned())
    }

    fn run(&self, args: &[&str]) -> Option<String> {
        self.run_env(args, &[])
    }
}

// ---- state

fn state_fixture() -> Dir {
    let dir = Dir::new();
    for name in ["doc/doc.tex", "doc/doc.pdf", "doc/doc.synctex", "doc/doc.aux", "doc/doc.log", "doc/doc.fmt",
                 "doc/sections/a.tex", "doc/sections/a.aux", "doc/a b/c\u{e8}.tex", "doc/tikz-cache/f.pdf",
                 "doc/tikz-cache/f.md5", "doc/.hidden", "doc/.latex-preview/x.tex", "outside.sty"] {
        dir.write(name, name);
    }
    let outside = dir.0.join("outside.sty");
    dir.write("doc/doc.fls", format!("PWD x\nINPUT {}\nINPUT doc.tex\nINPUT ./gone.w18\n", outside.display()));
    dir
}

/// Run a state command in the document folder of the fixture.
fn state(dir: &Dir, args: &[&str], env: &[(&str, &str)]) -> Option<String> {
    let output = Command::new(env!("CARGO_BIN_EXE_latex-tools"))
        .args(["state", args[0], "doc"]).args(&args[1..]).envs(env.iter().copied())
        .current_dir(dir.0.join("doc")).output().unwrap();
    output.status.success().then(|| String::from_utf8(output.stdout).unwrap().trim_end().to_owned())
}

#[test]
fn state_accepts_only_an_unchanged_build() {
    let dir = state_fixture();
    let run = |args: &[&str]| state(&dir, args, &[]);
    let same = || state(&dir, &["check", "key", "-1"], &[]).is_some();
    assert!(!same());
    let guard = run(&["guard"]).unwrap();
    run(&["record", "key", "-1", &guard]).unwrap();
    assert!(same());
    assert!(run(&["check", "other", "-1"]).is_none());
    assert!(run(&["check", "key", "1"]).is_none());
    assert!(state(&dir, &["check", "key", "-1"], &[("TEXINPUTS", "x:")]).is_none());
    for name in ["doc/sections/a.tex", "doc/sections/a.aux", "doc/doc.pdf", "doc/tikz-cache/f.pdf"] {
        let old = dir.read(name);
        dir.write(name, "changed!");
        assert!(!same(), "{name}");
        dir.write(name, old);
        assert!(same(), "{name}");
    }
    for ignored in ["doc/doc.log", "doc/.latex-preview/x.tex", "doc/doc.fmt"] {
        dir.write(ignored, "changed");
        assert!(same(), "{ignored}");
    }
    dir.write("doc/new.tex", "new");
    assert!(!same());
    fs::remove_file(dir.0.join("doc/new.tex")).unwrap();
    assert!(same());
    dir.write("outside.sty", "changed");
    assert!(!same());
    for guard in ["wrong", ""] {
        run(&["record", "key", "-1", guard]).unwrap();
        assert!(run(&["recorded"]).is_none());
    }
    run(&["record", "key", "-1", &guard]).unwrap();
    assert!(same());
    run(&["clear"]).unwrap();
    assert!(!same());
}

#[test]
fn state_knows_when_another_pass_is_needed() {
    let dir = state_fixture();
    let run = |args: &[&str]| state(&dir, args, &[]);
    dir.write("doc/doc.bib", "x");
    let guard = run(&["guard"]).unwrap();
    run(&["record", "key", "-1", &guard]).unwrap();
    let settled = run(&["recorded"]).unwrap();
    let same = || run(&["settled"]).unwrap() == settled;
    assert!(same());
    // Neither the text nor a new image of a figure is read back by the next pass.
    for name in ["doc/sections/a.tex", "doc/tikz-cache/f.pdf", "doc/tikz-cache/f.md5", "doc/doc.pdf"] {
        dir.write(name, "changed");
        assert!(same(), "{name}");
    }
    assert_ne!(run(&["guard"]).unwrap(), guard);
    for name in ["doc/doc.aux", "doc/sections/a.aux", "doc/doc.bib", "doc/doc.toc", "doc/doc.idx"] {
        let old = fs::read(dir.0.join(name)).ok();
        dir.write(name, "changed");
        assert!(!same(), "{name}");
        match old {
            Some(old) => drop(dir.write(name, old)),
            None => fs::remove_file(dir.0.join(name)).unwrap(),
        }
        assert!(same(), "{name}");
    }
    std::os::unix::fs::symlink(dir.0.join("outside.sty"), dir.0.join("doc/link.tex")).unwrap();
    assert!(run(&["guard"]).is_none());
}

// ---- deps

const PROBE: &str = concat!(r"\edef\ip@file{\jobname.w18}", "\n", r#"\ShellEscape{uname -s > "\ip@file"}"#, "\n",
    r"\CatchFileDef\@tempa{\ip@file}{}", "\n", r#"\ShellEscape{rm -- "\ip@file"}"#);

#[test]
fn dependencies_are_captured_and_fingerprinted() {
    let dir = Dir::new();
    dir.write("main.tex", "x");
    dir.write("ifplatform.sty", PROBE);
    dir.write("loader.ltx", "x");
    let capture = |inputs: &[&str]| {
        dir.write("main.fls", inputs.iter().map(|i| format!("INPUT {i}\n")).collect::<String>());
        dir.run(&["deps", "capture", "main.tex", "main.fls", "out.json", "loader.ltx"]).map(|_| dir.read("out.json"))
    };
    let found = capture(&["main.tex", "./ifplatform.sty", "loader.ltx", "/bin/sh"]).unwrap();
    assert!(found.contains("[\"local\",\"ifplatform.sty\"]") && found.contains("\"external\""));
    assert!(!found.contains("main.tex") && !found.contains("loader"));
    assert!(capture(&["main.tex"]).is_none());
    assert!(capture(&["ifplatform.sty", "gone.sty"]).is_none());
    assert!(capture(&["ifplatform.sty", "other.w18"]).is_none());
    // The deleted probe file is accepted only for the recognized package.
    assert!(capture(&["ifplatform.sty", "main.w18"]).unwrap().contains("platform-probe"));
    let print = |env: &[(&str, &str)]| dir.run_env(&["deps", "fingerprint", "out.json"], env).unwrap();
    let before = print(&[]);
    assert_eq!(before, print(&[]));
    assert_ne!(before, print(&[("TEXINPUTS", "x:")]));
    dir.write("ifplatform.sty", "changed");
    assert_ne!(before, print(&[]));
    assert!(capture(&["ifplatform.sty", "main.w18"]).is_none());
    dir.write("out.json", "[[\"other\",\"main.tex\"]]");
    assert!(dir.run(&["deps", "fingerprint", "out.json"]).is_none());
}

// ---- preamble

#[test]
fn preamble_boundary() {
    let dir = Dir::new();
    let kind = |mode: &str, source: &str| {
        dir.write("doc.tex", source);
        dir.run(&["preamble", "kind", mode, "doc.tex"])
    };
    let class = "\\documentclass{article}\n";
    let marker = "\\csname endofdump\\endcsname\n";
    let body = "\\begin{document}\nText\n";
    let explicit = Some("explicit".to_owned());
    let automatic = Some("automatic".to_owned());
    assert_eq!(kind("explicit", &format!("{class}{marker}{body}")), explicit);
    assert_eq!(kind("auto", &format!("{class}{marker}{body}")), explicit);
    assert_eq!(dir.run(&["preamble", "prefix", "auto", "doc.tex"]).unwrap(), format!("{class}{marker}").trim_end());
    assert_eq!(kind("off", &format!("{class}{marker}{body}")), None);
    assert_eq!(kind("explicit", &format!("{class}{body}")), None);
    for preamble in ["", "% \\input{x}\n", "\\% \\inputs\n", "%!TeX program = pdflatex\n"] {
        assert_eq!(kind("auto", &format!("{class}{preamble}{body}")), automatic, "{preamble}");
    }
    for preamble in [marker.repeat(2).as_str(), "\\input{x}\n", "\\newcommand{\\d}{\\today}\n", "\\\\% \\csname\n\\csname x\\endcsname\n",
                     "% !TeX program = xelatex\n", "\\tikzexternalize\n", "\\catcode`\\@=11\n"] {
        assert_eq!(kind("auto", &format!("{class}{preamble}{body}")), None, "{preamble}");
    }
    for source in [body.to_owned(), class.to_owned(), format!("{class}{body}{body}"), format!("{class}{body}{marker}")] {
        assert_eq!(kind("auto", &source), None, "{source}");
    }
}

#[test]
fn unknown_loader_is_refused() {
    let dir = Dir::new();
    let hooks = "\\def\\MYLATEX@opens {\\let\\MYLATEX@opens \\@undefined}\n   \\dump\n}% \\endofdump\n";
    let adapt = |kind: &str, source: &str| {
        dir.write("loader.ltx", source);
        dir.run(&["preamble", "adapter", kind, "loader.ltx", "out.ltx"]).map(|_| dir.read("out.ltx"))
    };
    let explicit = adapt("explicit", hooks).unwrap();
    assert!(explicit.contains("\\HPC@fastsoul\n   \\dump") && !explicit.contains("HPC@pendingpage"));
    let automatic = adapt("automatic", hooks).unwrap();
    assert!(automatic.contains("HPC@pendingpage") && automatic.contains("HPC@deferindex"));
    assert!(adapt("automatic", "\\dump").is_none());
    assert!(adapt("automatic", &hooks.repeat(2)).is_none());
}

// ---- scope

struct Scope(Dir);

impl Scope {
    fn new() -> Self {
        let dir = Dir::new();
        let scope = Scope(dir);
        for name in ["a", "b", "c", "d"] {
            scope.section(name, "Text.\n");
        }
        scope.section("c", FIGURE);
        scope.main("\\include{a}\n\\include{b}\n\\include{c}\n\\include{d}\n");
        scope
    }

    fn section(&self, name: &str, source: &str) {
        self.0.write(&format!("{name}.tex"), source);
        self.0.write(&format!("{name}.aux"), format!("\\relax \n\\@setckpt{{{name}}}{{\n\\setcounter{{page}}{{3}}\n\\setcounter{{x}}{{-1}}\n}}\n"));
    }

    fn main(&self, body: &str) {
        self.0.write("main.tex", format!("\\documentclass{{article}}\n\\tikzexternalize[prefix=tikz-cache/]\n\
            \\csname endofdump\\endcsname\n\\begin{{document}}\n{body}\\end{{document}}\n"));
    }

    fn run(&self) -> Option<String> {
        self.0.run(&["scope", "main", "fig", "out.aux", "out.tex"])
    }

    fn needs(&self, sections: &str) -> bool {
        self.run() == Some(format!("\\includeonly{{{sections}}}"))
    }
}

#[test]
fn figure_needs_its_section_and_the_earlier_checkpoints() {
    let scope = Scope::new();
    assert!(scope.needs("c"));
    let aux = scope.0.read("out.aux");
    assert!(aux.contains("\\@setckpt{a}") && aux.contains("\\@setckpt{b}") && !aux.contains("\\@setckpt{c}"));
    let worker = scope.0.read("out.tex");
    assert!(worker.contains("\\csname endofdump\\endcsname\n\\def\\tikzexternalrealjob{main}\\includeonly{c}\n\\tikzexternalize"));
    scope.section("d", "\\newcommand{\\y}{1}\n");
    scope.main("\\include{a}\n\\include{gone}\n% \\include{b}\n\\include{c}\n\\include{d}\n");
    assert!(scope.needs("c"));
}

#[test]
fn definitions_outside_groups_are_kept() {
    let scope = Scope::new();
    scope.0.write("macros.tex", "\\def\\x{1}\n");
    scope.0.write("latin.tex", b"\xff");
    for source in [r"\newcommand{\x}{1}", r"\tikzset{a/.style=red}", r"\def\x{1}", r"\definecolor{a}{RGB}{1,2,3}",
                   r"\bfseries text", r"100\% \def\x{1}", r"{\gdef\x{1}}", r"\begin{center}\global\let\x\y\end{center}",
                   r"{\newcounter{a}}", "{", "}", r"\begin{center}", r"\input{macros}", r"\\% \def\x{1}
                   \itshape"] {
        scope.section("a", source);
        assert!(scope.needs("a,c"), "{source}");
    }
    for source in [r"\begin{tikzpicture}\colorlet{a}{red}\end{tikzpicture}", r"{\def\x{1}}", r"\textbf{bold} $a_{1}$",
                   r"% \def\x{1}", r"\\global state", r"\definition{term}", r"\{ \}", r"\lstinline|}| text",
                   r"\verb+{+ text", r"\lstinline[language=C]{\def}", "\\begin{lstlisting}\n} \\def\\x %\n\\end{lstlisting}",
                   "\\begin{verbatim*}}\\def%\n\\end{verbatim*}", r"{\input{macros}}", "\u{e8} \\deft \\let@"] {
        scope.section("a", source);
        assert!(scope.needs("c"), "{source}");
    }
}

#[test]
fn unclear_figures_use_the_whole_document() {
    let cases: [(&str, fn(&Scope)); 11] = [
        ("duplicate figure", |s| s.section("d", FIGURE)),
        ("figure not found", |s| s.section("c", "Text.")),
        ("dynamic input", |s| s.section("a", "\\input\\name\n")),
        ("missing input", |s| s.section("a", "\\input{absent}\n")),
        ("recursive input", |s| s.section("a", "\\input{a}\n")),
        ("parent input", |s| s.section("a", "\\input{../a}\n")),
        ("missing checkpoint", |s| fs::remove_file(s.0 .0.join("b.aux")).unwrap()),
        ("incomplete checkpoint", |s| { s.0.write("b.aux", "\\relax \n\\@setckpt{b}{\n\\setcounter{page}{3}\n"); }),
        ("figure in the main file", |s| s.main(&format!("\\include{{c}}\n{}", FIGURE.replace("fig", "other")))),
        ("no sections", |s| s.main("Text.\n")),
        ("repeated section", |s| s.main("\\include{c}\n\\include{c}\n")),
    ];
    for (name, change) in cases {
        let scope = Scope::new();
        assert!(scope.needs("c"));
        change(&scope);
        assert_eq!(scope.run(), None, "{name}");
    }
}

#[test]
fn missing_figures_are_counted() {
    let scope = Scope::new();
    assert_eq!(scope.0.run(&["figures", "missing", "main"]).unwrap(), "1");
    scope.section("d", &format!("{}% {FIGURE}", FIGURE.replace("fig", "other")));
    assert_eq!(scope.0.run(&["figures", "missing", "main"]).unwrap(), "2");
    scope.0.write("tikz-cache/fig.pdf", "x");
    assert_eq!(scope.0.run(&["figures", "missing", "main"]).unwrap(), "1");
}

// ---- compare and inventory

fn git(dir: &Path, args: &[&str]) {
    assert!(Command::new("git").arg("-C").arg(dir).args(args).output().unwrap().status.success());
}

#[test]
fn compare_uses_tracked_sources_and_reports_differences() {
    let dir = Dir::new();
    git(&dir.0, &["init", "-q"]);
    dir.write("repo/notes/doc.tex", "x");
    dir.write("repo/notes/untracked.fmt", "x");
    let main = dir.0.join("repo/notes/doc.tex");
    git(&dir.0, &["add", "repo/notes/doc.tex"]);
    // A builder that prints a different PDF in the cached build when asked to.
    let builder = dir.write("builder.sh", "#!/bin/sh\ncd \"$(dirname \"$2\")\" || exit 1\n\
        [ ! -e untracked.fmt ] || exit 1\ntext=same\n[ -z \"$DIFFERENT\" ] || text=$LATEX_PREAMBLE-text\n\
        printf '\\\\documentclass{article}\\\\begin{document}%s\\\\end{document}' \"$text\" > out.tex\n\
        pdflatex -interaction=batchmode -jobname=doc out.tex\n");
    Command::new("chmod").arg("+x").arg(&builder).status().unwrap();
    if Command::new("pdflatex").arg("--version").output().is_err() || Command::new("pdfinfo").arg("-v").output().is_err() {
        return;
    }
    let tmp = dir.write("tmp/keep", "");
    let env = [("LATEX_BUILDER", builder.to_str().unwrap()), ("TMPDIR", tmp.parent().unwrap().to_str().unwrap())];
    let args = ["compare", "--warm-runs", "0", main.to_str().unwrap()];
    assert!(dir.run_env(&args, &env).unwrap().contains("1/1 pages identical, text identical"));
    assert!(dir.run_env(&args, &[env[0], env[1], ("DIFFERENT", "1")]).is_none());
}

#[test]
fn inventory_lists_main_documents() {
    let dir = Dir::new();
    git(&dir.0, &["init", "-q"]);
    dir.write("a.tex", "\\documentclass{article}\n\\begin{document}\n\\include{b}\n\\end{document}\n");
    dir.write("b.tex", "Text");
    dir.write("untracked.tex", "\\documentclass{article}");
    git(&dir.0, &["add", "a.tex", "b.tex"]);
    let list = dir.run(&["inventory", "--json"]).unwrap();
    assert!(list.contains("\"a.tex\"") && list.contains("\"automatic\"") && list.contains("\"includes\": 1"));
    assert!(!list.contains("b.tex") && !list.contains("untracked"));
}
