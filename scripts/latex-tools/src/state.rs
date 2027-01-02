//! Reuse of an unchanged build.
//!
//! After a complete build, the state file records a hash of every local input and
//! output, of the external TeX inputs and of the environment. Any change, or any
//! doubt, means that the document must be built again.
use crate::util::*;
use sha2::{Digest, Sha256};
use std::collections::{BTreeSet, HashMap};
use std::fs::{self, Metadata};
use std::os::unix::fs::MetadataExt;
use std::path::{Component, Path, PathBuf};

const IGNORE_SUFFIX: &[&str] = &[".log", ".blg", ".ilg", ".auxlock", ".build.lock",
    ".fdb_latexmk", ".fls", ".figlist", ".makefile"];
const IGNORE_PREFIX: &[&str] = &[".latex-preview", ".latex-parallel.", ".latex-build-state"];
const GENERATED_SUFFIX: &[&str] = &[".aux", ".bbl", ".idx", ".ind", ".toc", ".out", ".lof", ".lot",
    ".lol", ".fmt", ".fmt.sha256", ".fmt.inputs.json", ".tikz.sha256",
    ".synctex", ".synctex.gz", ".dpth", ".dep", ".md5"];
const REREAD: &[&str] = &[".aux", ".bbl", ".idx", ".ind", ".toc", ".out", ".lof", ".lot", ".lol",
    ".bib", ".bst", ".ist"];

type Identity = (u64, u64, i128, i128);

fn identity(m: &Metadata) -> Identity {
    (m.ino(), m.size(), mtime_ns(m), ctime_ns(m))
}

fn ends(name: &[u8], suffixes: &[&str]) -> bool {
    suffixes.iter().any(|s| name.ends_with(s.as_bytes()))
}

fn name(path: &Path) -> &[u8] {
    bytes(Path::new(path.file_name().unwrap_or_default()))
}

/// The part of a name from its last dot.
fn suffix(name: &[u8]) -> &[u8] {
    match name.iter().rposition(|b| *b == b'.') {
        Some(i) if i > 0 && i + 1 < name.len() => &name[i..],
        _ => b"",
    }
}

fn in_figure_cache(path: &Path) -> bool {
    path.components().any(|c| c.as_os_str() == "tikz-cache")
}

struct Tree<'a> {
    root: PathBuf,
    stem: &'a str,
    files: Vec<PathBuf>,
    /// Digests of this process, reused only while the file is unchanged.
    digests: HashMap<PathBuf, (Identity, String)>,
}

impl<'a> Tree<'a> {
    fn new(stem: &'a str) -> Result<Self> {
        let root = std::env::current_dir().and_then(fs::canonicalize).map_err(text)?;
        let mut tree = Tree { root, stem, files: Vec::new(), digests: HashMap::new() };
        tree.scan()?;
        Ok(tree)
    }

    fn scan(&mut self) -> Result<()> {
        let format = format!(".{}.format.", self.stem);
        let skip = |name: &[u8]| {
            IGNORE_PREFIX.iter().any(|p| name.starts_with(p.as_bytes())) || name.starts_with(format.as_bytes())
        };
        self.files = files(&self.root, &skip).map_err(text)?;
        Ok(())
    }

    /// Hash the selected files on several threads.
    fn hash(&mut self, selected: &[&PathBuf], links: bool) -> Result<Vec<String>> {
        let (root, known) = (&self.root, &self.digests);
        let one = |rel: &PathBuf| -> Result<(Identity, String)> {
            let path = root.join(rel);
            if !links && fs::symlink_metadata(&path).map_err(text)?.is_symlink() {
                return Err("Untracked symlink".into());
            }
            let before = identity(&fs::metadata(&path).map_err(text)?);
            if let Some((seen, digest)) = known.get(rel) {
                if *seen == before {
                    return Ok((before, digest.clone()));
                }
            }
            let digest = hash_file(&path).map_err(text)?;
            if identity(&fs::metadata(&path).map_err(text)?) != before {
                return Err("Input changed during snapshot".into());
            }
            Ok((before, digest))
        };
        let results = parallel(selected, workers(), |rel| one(rel));
        let mut digests = Vec::with_capacity(results.len());
        for (i, result) in results.into_iter().enumerate() {
            let result = result?;
            digests.push(result.1.clone());
            self.digests.insert(selected[i].clone(), result);
        }
        Ok(digests)
    }

    fn source_guard(&mut self) -> Result<String> {
        let pdf = format!("{}.pdf", self.stem);
        let files = std::mem::take(&mut self.files);
        let selected: Vec<&PathBuf> = files
            .iter()
            .filter(|p| {
                let name = name(p);
                !in_figure_cache(p) && name != pdf.as_bytes()
                    && !ends(name, IGNORE_SUFFIX) && !ends(name, GENERATED_SUFFIX)
            })
            .collect();
        let value = self.hash(&selected, false).map(|d| pairs(&selected, &d));
        self.files = files;
        value
    }

    /// Hash what the next pass would read back: references, contents, index and
    /// bibliography, with the sources of the last two. A pass that leaves it as it
    /// was after a complete build needs no other pass.
    fn settled(&mut self) -> Result<String> {
        let files = std::mem::take(&mut self.files);
        let selected: Vec<&PathBuf> = files
            .iter()
            .filter(|p| {
                let suffix = suffix(name(p));
                !in_figure_cache(p) && (REREAD.iter().any(|s| s.as_bytes() == suffix) || ends(name(p), &["latexmkrc"]))
            })
            .collect();
        let value = self.hash(&selected, true).map(|d| pairs(&selected, &d));
        self.files = files;
        value
    }

    fn snapshot(&mut self, key: &str, synctex: &str) -> Result<String> {
        let stem = self.stem;
        let filled = |suffix: &str| {
            fs::metadata(self.root.join(format!("{stem}{suffix}"))).is_ok_and(|m| m.is_file() && m.size() > 0)
        };
        let fls = self.root.join(format!("{stem}.fls"));
        if !filled(".pdf") || !fls.is_file() {
            return Err("Missing complete output or recorder file".into());
        }
        if synctex != "0" && !filled(if synctex == "1" { ".synctex.gz" } else { ".synctex" }) {
            return Err("Missing SyncTeX output".into());
        }
        let mut hash = Sha256::new();
        let mut feed = |line: String| {
            hash.update(line.as_bytes());
            hash.update(b"\n");
        };
        feed(format!("[\"version\",1,{},{},{},\"{}\"]",
            json(stem.as_bytes()), json(key.as_bytes()), json(synctex.as_bytes()), today()));
        for name in ["PATH", "TEXINPUTS", "TEXMFCNF", "TEXMFHOME", "TEXMFLOCAL",
                     "TEXMFSYSVAR", "TEXMFSYSCONFIG", "TEXMFVAR", "TEXMFCONFIG",
                     "SOURCE_DATE_EPOCH", "FORCE_SOURCE_DATE", "TZ", "LANG", "LC_ALL"] {
            feed(format!("[\"{name}\",{}]", json(&env_bytes(name))));
        }
        let files = std::mem::take(&mut self.files);
        let selected: Vec<&PathBuf> = files.iter().filter(|p| !ends(name(p), IGNORE_SUFFIX) && !name(p).ends_with(b".fmt")).collect();
        let digests = self.hash(&selected, false)?;
        for (path, digest) in selected.iter().zip(&digests) {
            feed(format!("[\"local\",{},\"{digest}\"]", json(bytes(path))));
        }
        // The formats are left out: an unchanged build does not load them.
        // Real external TeX inputs and their current metadata.
        let mut external: BTreeSet<Vec<std::ffi::OsString>> = BTreeSet::new();
        let recorder = fs::read(&fls).map_err(text)?;
        let names: BTreeSet<&[u8]> = recorder
            .split(|b| matches!(b, b'\n' | b'\r'))
            .filter_map(|line| line.strip_prefix(b"INPUT "))
            .collect();
        for name in names {
            let path = self.root.join(Path::new(<std::ffi::OsStr as std::os::unix::ffi::OsStrExt>::from_bytes(name)));
            let path = match fs::canonicalize(&path) {
                Ok(path) => path,
                // A deleted temporary file of the document is not an external input.
                Err(_) if lexical(&path).starts_with(&self.root) => continue,
                Err(error) => return Err(text(error)),
            };
            if !path.starts_with(&self.root) {
                external.insert(path.components().map(|c| c.as_os_str().to_owned()).collect());
            }
        }
        for parts in &external {
            let path: PathBuf = parts.iter().collect();
            let m = fs::metadata(&path).map_err(text)?;
            feed(format!("[\"external\",{},{},{},{}]", json(bytes(&path)), m.size(), mtime_ns(&m), ctime_ns(&m)));
        }
        feed(format!("[\"external-list\",{}]", external.len()));
        Ok(hex(&hash.finalize()))
    }
}

fn lexical(path: &Path) -> PathBuf {
    let mut out = PathBuf::new();
    for part in path.components() {
        match part {
            Component::ParentDir => {
                out.pop();
            }
            Component::CurDir => {}
            part => out.push(part),
        }
    }
    out
}

fn pairs(paths: &[&PathBuf], digests: &[String]) -> String {
    let mut hash = Sha256::new();
    for (path, digest) in paths.iter().zip(digests) {
        hash.update(format!("[{}, \"{digest}\"]\n", json(bytes(path))).as_bytes());
    }
    hex(&hash.finalize())
}

pub fn today() -> String {
    // SAFETY: both calls only write to the local values passed to them.
    let date = unsafe {
        let now = libc::time(std::ptr::null_mut());
        let mut date: libc::tm = std::mem::zeroed();
        libc::localtime_r(&now, &mut date);
        date
    };
    format!("{:04}-{:02}-{:02}", date.tm_year + 1900, date.tm_mon + 1, date.tm_mday)
}

fn read(state: &Path) -> Result<serde_json::Value> {
    serde_json::from_slice(&fs::read(state).map_err(text)?).map_err(text)
}

fn check(state: &Path, stem: &str, key: &str, synctex: &str) -> Result<bool> {
    let recorded = read(state)?;
    let wanted = recorded["key"].as_str().ok_or("Invalid state")?;
    Ok(wanted == Tree::new(stem)?.snapshot(key, synctex)?)
}

fn record(state: &Path, stem: &str, key: &str, synctex: &str, guard: &str) -> Result<()> {
    let mut tree = Tree::new(stem)?;
    if guard.is_empty() || tree.source_guard()? != guard {
        return Err("Source changed during build".into());
    }
    let settled = tree.settled()?;
    let value = tree.snapshot(key, synctex)?;
    let dir = state.parent().ok_or("Invalid state path")?;
    fs::create_dir_all(dir).map_err(text)?;
    let temporary = dir.join(format!("tmp{}", std::process::id()));
    fs::write(&temporary, serde_json::json!({"key": value, "settled": settled}).to_string()).map_err(text)?;
    fs::rename(&temporary, state).map_err(text)
}

pub fn main(args: &[&str]) -> i32 {
    let [action, stem, rest @ ..] = args else { return 2 };
    let state = PathBuf::from(format!(".latex-build-state/{stem}.json"));
    let print = |value: Result<String>| value.map_or(1, |value| {
        println!("{value}");
        0
    });
    match (*action, rest) {
        ("guard", []) => print(Tree::new(stem).and_then(|mut t| t.source_guard())),
        ("settled", []) => print(Tree::new(stem).and_then(|mut t| t.settled())),
        ("recorded", []) => print(read(&state).and_then(|s| Ok(s["settled"].as_str().ok_or("Invalid state")?.into()))),
        ("check", [key, synctex]) => i32::from(!check(&state, stem, key, synctex).unwrap_or(false)),
        ("clear", []) => {
            let _ = fs::remove_file(&state);
            i32::from(state.exists())
        }
        ("record", [key, synctex, guard]) => {
            if record(&state, stem, key, synctex, guard).is_err() {
                let _ = fs::remove_file(&state);
            }
            0
        }
        _ => 2,
    }
}
