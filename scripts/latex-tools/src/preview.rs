//! Typeset one section, in a private copy, without touching the complete document.
use crate::util::*;
use regex::Regex;
use sha2::{Digest, Sha256};
use std::fs;
use std::os::fd::AsRawFd;
use std::path::{Path, PathBuf};
use std::process::{Command, Stdio};

const BEGIN: &str = r"\begin{document}";
const SKIP: &[&str] = &[".log", ".fls", ".fdb_latexmk", ".synctex", ".synctex.gz", ".figlist",
    ".makefile", ".auxlock", ".build.lock"];

struct Section {
    folder: PathBuf,
    stem: String,
    name: String,
}

/// Find the main document and the \include that lead to a file.
fn find(file: &Path) -> Result<Section> {
    let file = fs::canonicalize(file).map_err(|_| "Save the file first")?;
    let folder = file.ancestors().skip(1).find(|p| p.ends_with("notes")).ok_or("The file is not in a notes folder")?;
    let class = Regex::new(r"(?m)^[ \t]*\\documentclass(?:\s*\[|\s*\{)").unwrap();
    let include = Regex::new(r"(?m)^[ \t]*\\include\{([A-Za-z0-9_./-]+)\}").unwrap();
    let input = Regex::new(r"(?m)^[ \t]*\\input\{([A-Za-z0-9_./-]+)\}").unwrap();
    fn reaches(folder: &Path, path: &Path, wanted: &Path, input: &Regex, seen: &mut Vec<PathBuf>) -> bool {
        let Ok(path) = fs::canonicalize(path) else { return false };
        if path == wanted {
            return true;
        }
        if seen.contains(&path) || !path.starts_with(folder) {
            return false;
        }
        seen.push(path.clone());
        let Ok(source) = read_text(&path) else { return false };
        input.captures_iter(&source).any(|c| {
            let plain = folder.join(&c[1]);
            let path = if plain.is_file() { plain } else { folder.join(format!("{}.tex", &c[1])) };
            reaches(folder, &path, wanted, input, seen)
        })
    }
    let mut found = Vec::new();
    for entry in fs::read_dir(folder).map_err(text)? {
        let main = entry.map_err(text)?.path();
        if main.extension().is_none_or(|e| e != "tex") {
            continue;
        }
        let source = read_text(&main)?;
        if !class.is_match(&source) {
            continue;
        }
        let stem = main.file_stem().and_then(|s| s.to_str()).unwrap_or_default().to_owned();
        for section in include.captures_iter(&source) {
            let path = folder.join(format!("{}.tex", &section[1]));
            if reaches(folder, &path, &file, &input, &mut Vec::new()) {
                found.push(Section { folder: folder.into(), stem: stem.clone(), name: section[1].into() });
            }
        }
    }
    match found.len() {
        1 => Ok(found.remove(0)),
        0 => Err("No section includes this file. Open a section, not the main document".into()),
        _ => Err("Several sections include this file: open one of them".into()),
    }
}

/// Hash everything that can change the preview.
fn key(s: &Section) -> Result<String> {
    let format = format!(".{}.format.", s.stem);
    let skip = |name: &[u8]| {
        name.starts_with(b".latex-") || name.starts_with(format.as_bytes())
            || SKIP.iter().any(|suffix| name.ends_with(suffix.as_bytes()))
    };
    let pdf = PathBuf::from(format!("{}.pdf", s.stem));
    let files: Vec<PathBuf> = files(&s.folder, &skip).map_err(text)?
        .into_iter().filter(|p| *p != pdf && p.extension().is_none_or(|e| e != "fmt")).collect();
    let mut hash = Sha256::new();
    let mut feed = |value: &[u8]| {
        hash.update(value.len().to_string());
        hash.update(b":");
        hash.update(value);
    };
    for (path, digest) in files.iter().zip(parallel(&files, workers(), |p| hash_file(&s.folder.join(p)))) {
        feed(bytes(path));
        feed(digest.map_err(text)?.as_bytes());
    }
    feed(s.name.as_bytes());
    feed(crate::state::today().as_bytes());
    let tool = std::env::current_exe().map_err(text)?;
    let engine = find_program("pdflatex").ok_or("pdfLaTeX is not installed")?;
    for path in [tool, engine, crate::key::tex_root().join("tlpkg/texlive.tlpdb")] {
        feed(bytes(&path));
        feed(stamp(&path).as_bytes());
    }
    feed(crate::deps::fingerprint(&PathBuf::from(format!(".{}.fmt.inputs.json", s.stem)))?.as_bytes());
    Ok(hex(&hash.finalize()))
}

struct Stage(PathBuf);

impl Drop for Stage {
    fn drop(&mut self) {
        let _ = fs::remove_dir_all(&self.0);
    }
}

fn run(command: &mut Command) -> Result<bool> {
    command.status().map(|s| s.success()).map_err(|e| format!("{:?}: {e}", command.get_program()))
}

fn preview(file: &Path, force: bool) -> Result<PathBuf> {
    let s = find(file)?;
    let stem = &s.stem;
    // The keys use paths relative to the document.
    std::env::set_current_dir(&s.folder).map_err(text)?;
    if !Path::new(&format!("{stem}.aux")).is_file() || !Path::new(&format!("{}.aux", s.name)).is_file() {
        return Err("Build the complete document once, so that references are known".into());
    }
    let lock = fs::File::create(format!(".{stem}.build.lock")).map_err(text)?;
    // SAFETY: the descriptor stays open for the whole call.
    if unsafe { libc::flock(lock.as_raw_fd(), libc::LOCK_EX) } != 0 {
        return Err("Cannot lock the document".into());
    }
    fs::create_dir_all(".latex-preview").map_err(text)?;
    let out = s.folder.join(".latex-preview").join(format!("{stem}-{}.pdf", s.name.replace('/', "-")));
    let state = out.with_extension("key");
    let before = key(&s)?;
    if !force && out.is_file() && fs::read_to_string(&state).is_ok_and(|k| k == before) {
        println!("Preview unchanged: {}", out.display());
        return Ok(out);
    }
    // Next to the document, so that relative paths keep working.
    let parent = s.folder.parent().ok_or("Unsupported folder")?;
    let stage = Stage(parent.join(format!(".latex-preview.{}", std::process::id())));
    fs::create_dir(&stage.0).map_err(text)?;
    let mut copy = Command::new("rsync");
    copy.arg("-a").args([format!("--exclude=/{stem}.pdf"), "--exclude=/.latex-preview/".into()]);
    copy.args(SKIP.iter().map(|suffix| format!("--exclude=*{suffix}")));
    copy.arg(format!("{}/", s.folder.display())).arg(format!("{}/", stage.0.display()));
    if !run(&mut copy)? {
        return Err("Cannot copy the document".into());
    }
    let main = stage.0.join(format!("{stem}.tex"));
    let source = read_text(&main)?;
    let mut lines: Vec<&str> = source.lines().collect();
    let begin: Vec<usize> = (0..lines.len()).filter(|&i| lines[i].trim() == BEGIN).collect();
    let [begin] = begin[..] else { return Err("Expected one \\begin{document} line".into()) };
    // Select the section after \begin{document}: the preamble, and so its
    // format, does not change. \includeonly is not allowed there. LaTeX compares
    // the names as strings, hence \detokenize.
    let only = format!("\\makeatletter\\@partswtrue\\xdef\\@partlist{{\\detokenize{{{}}}}}\\makeatother", s.name);
    for line in &mut lines {
        if line.trim() == r"\tableofcontents" {
            *line = "%";
        }
    }
    lines.insert(begin + 1, &only);
    fs::write(&main, lines.join("\n") + "\n").map_err(text)?;
    let builder = std::env::var_os("LATEX_BUILDER").map(PathBuf::from)
        .ok_or("Start the preview with latex-tools.sh preview")?;
    let cached = run(Command::new(builder).arg("ensure-format").arg(&main))?;
    // Figures drawn with another preamble must not be reused.
    let stamp_of = |name: &str| fs::read(stage.0.join(format!(".{stem}.{name}.sha256"))).unwrap_or_default();
    let figures = stage.0.join("tikz-cache");
    if stamp_of("tikz") != stamp_of("figure-key.fmt") && figures.is_dir() {
        fs::remove_dir_all(&figures).map_err(text)?;
    }
    if source.contains("prefix=tikz-cache/") {
        fs::create_dir_all(&figures).map_err(text)?;
    }
    let mut tex = Command::new("pdflatex");
    if cached {
        tex.arg(format!("-fmt={stem}"));
    }
    tex.args(["-shell-escape", "-synctex=0", "-interaction=nonstopmode", "-halt-on-error", "-file-line-error"]);
    if !run(tex.arg(format!("{stem}.tex")).current_dir(&stage.0))? {
        return Err("pdfLaTeX failed".into());
    }
    if key(&s)? != before {
        return Err("The sources changed during the preview: try again".into());
    }
    // A failed preview leaves the last good one in place.
    let temporary = out.with_extension("tmp");
    let _ = fs::remove_file(&state);
    fs::copy(stage.0.join(format!("{stem}.pdf")), &temporary).map_err(text)?;
    fs::rename(&temporary, &out).map_err(text)?;
    fs::write(&state, before).map_err(text)?;
    println!("Preview: {}", out.display());
    Ok(out)
}

pub fn main(args: &[&str]) -> i32 {
    let (options, files): (Vec<&str>, Vec<&str>) = args.iter().partition(|a| a.starts_with("--"));
    let [file] = files[..] else {
        eprintln!("usage: latex-tools.sh preview [--force] [--open] section.tex");
        return 2;
    };
    report(preview(Path::new(file), options.contains(&"--force")).and_then(|out| {
        if options.contains(&"--open") {
            Command::new("xdg-open").arg(out).stdout(Stdio::null()).stderr(Stdio::null()).spawn().map_err(text)?;
        }
        Ok(())
    }).map_err(|error| format!("Preview failed: {error}")))
}
