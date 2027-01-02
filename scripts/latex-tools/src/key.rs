//! Cache keys of the precompiled preamble and of the figures.
use crate::preamble::boundary;
use crate::util::*;
use sha2::{Digest, Sha256};
use std::path::{Path, PathBuf};
use std::process::Command;

const PATHS: &str = ".latex-build-state/tex-paths.json";

fn kpsewhich(args: &[&str]) -> Vec<PathBuf> {
    let output = Command::new("kpsewhich").args(args).output();
    let text = output.map(|o| String::from_utf8_lossy(&o.stdout).into_owned()).unwrap_or_default();
    text.lines().map(PathBuf::from).collect()
}

struct TexPaths {
    root: PathBuf,
    loader: PathBuf,
    base: PathBuf,
}

/// Everything that decides where TeX finds the loader and its base format.
fn search_key(paths: &TexPaths) -> String {
    let mut key = format!("{}\n", find_program("kpsewhich").unwrap_or_default().display());
    for (name, value) in std::env::vars_os() {
        let name = name.to_string_lossy();
        if name.starts_with("TEX") || name == "HOME" || name == "LATEXMK" {
            key += &format!("{name}={}\n", value.to_string_lossy());
        }
    }
    let mut files = vec![paths.loader.clone(), paths.base.clone()];
    for name in ["texmf.cnf", "tlpkg/texlive.tlpdb", "texmf-dist/ls-R", "texmf-dist/web2c/texmf.cnf",
                 "texmf-local/ls-R", "../texmf-local/ls-R", "texmf-var/ls-R", "texmf-config/ls-R"] {
        files.push(paths.root.join(name));
    }
    let home = PathBuf::from(std::env::var_os("HOME").unwrap_or_default());
    files.extend([home.join("texmf"), home.join("texmf/ls-R"), home.join("texmf/tex"), PathBuf::from("mylatexformat.ltx")]);
    // The directories of a user tree change when a package is added to it.
    for file in files {
        key += &format!("{}={}\n", file.display(), stamp(&file));
    }
    key
}

/// kpsewhich reads the whole TeX file index at each call: remember its answers.
fn tex_paths() -> TexPaths {
    let recorded = std::fs::read(PATHS).ok()
        .and_then(|data| serde_json::from_slice::<[String; 4]>(&data).ok());
    if let Some([key, root, loader, base]) = recorded {
        let paths = TexPaths { root: root.into(), loader: loader.into(), base: base.into() };
        if search_key(&paths) == key {
            return paths;
        }
    }
    let (root, files) = std::thread::scope(|scope| {
        let root = scope.spawn(|| kpsewhich(&["-var-value=TEXMFROOT"]));
        let files = kpsewhich(&["-engine=pdftex", "mylatexformat.ltx", "pdflatex.fmt"]);
        (root.join().unwrap(), files)
    });
    let find = |name: &str| files.iter().find(|p| p.ends_with(name)).cloned().unwrap_or_default();
    let paths = TexPaths {
        root: root.into_iter().next().unwrap_or_default(),
        loader: find("mylatexformat.ltx"),
        base: find("pdflatex.fmt"),
    };
    if paths.loader.is_file() && paths.base.is_file() {
        let show = |p: &Path| p.display().to_string();
        let record = [search_key(&paths), show(&paths.root), show(&paths.loader), show(&paths.base)];
        // A failure here only means that the search is repeated.
        let temporary = format!("{PATHS}.{}", std::process::id());
        let _ = std::fs::create_dir_all(".latex-build-state");
        if std::fs::write(&temporary, serde_json::to_vec(&record).unwrap_or_default()).is_ok() {
            let _ = std::fs::rename(&temporary, PATHS);
        }
    }
    paths
}

pub fn tex_root() -> PathBuf {
    tex_paths().root
}

/// Print the kind of preamble, the key of the figures, the key of the format and
/// the loader. The figure key leaves out the date: otherwise the first build of
/// each day would draw every figure again. A format can contain the date.
fn key(mode: &str, file: &str) -> Result<()> {
    let source = read_text(Path::new(file))?;
    let (kind, prefix) = boundary(&source, mode).ok_or("no supported preamble")?;
    let paths = tex_paths();
    if !paths.loader.is_file() {
        return Err("mylatexformat is not installed".into());
    }
    let stem = file.strip_suffix(".tex").unwrap_or(file);
    let mut hash = Sha256::new();
    let mut feed = |value: &str| {
        hash.update(value.len().to_string());
        hash.update(b":");
        hash.update(value);
    };
    feed(kind);
    feed(&prefix);
    // The code that decides what goes into a format or a figure.
    for code in [include_str!("deps.rs"), include_str!("index.tex"), include_str!("page.tex"),
                 include_str!("preamble.rs"), include_str!("scope.rs"), include_str!("soul.tex")] {
        feed(code);
    }
    let engine = find_program("pdftex").and_then(|p| std::fs::canonicalize(p).ok()).ok_or("pdftex not found")?;
    for path in [&engine, &paths.loader, &paths.base, &paths.root.join("tlpkg/texlive.tlpdb")] {
        feed(&path.display().to_string());
        feed(&stamp(path));
    }
    feed(&crate::deps::fingerprint(Path::new(&format!(".{stem}.fmt.inputs.json")))?);
    let figures = hex(&hash.finalize());
    let format = hex(&Sha256::digest(format!("{figures}\n{}", crate::state::today())));
    println!("{kind}\n{figures}\n{format}\n{}", paths.loader.display());
    Ok(())
}

pub fn main(args: &[&str]) -> i32 {
    let [mode @ ("explicit" | "auto" | "off"), file] = args else {
        eprintln!("usage: latex-tools key explicit|auto|off main.tex");
        return 2;
    };
    i32::from(key(mode, file).is_err())
}
