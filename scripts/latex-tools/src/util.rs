use sha2::{Digest, Sha256};
use std::ffi::OsStr;
use std::fmt::Write;
use std::fs::{self, File, Metadata};
use std::io::{self, Read};
use std::os::unix::ffi::OsStrExt;
use std::os::unix::fs::MetadataExt;
use std::path::{Path, PathBuf};

pub type Result<T> = std::result::Result<T, String>;

pub fn text<E: std::fmt::Display>(error: E) -> String {
    error.to_string()
}

pub fn hex(bytes: &[u8]) -> String {
    let mut out = String::with_capacity(bytes.len() * 2);
    for byte in bytes {
        let _ = write!(out, "{byte:02x}");
    }
    out
}

pub fn hash_file(path: &Path) -> io::Result<String> {
    let mut file = File::open(path)?;
    let mut hash = Sha256::new();
    let mut buffer = vec![0u8; 1 << 16];
    loop {
        let n = file.read(&mut buffer)?;
        if n == 0 {
            return Ok(hex(&hash.finalize()));
        }
        hash.update(&buffer[..n]);
    }
}

/// One JSON string in plain ASCII. Bytes
/// that are not UTF-8 become lone surrogates.
pub fn json(value: &[u8]) -> String {
    let mut out = String::from("\"");
    for chunk in value.utf8_chunks() {
        for c in chunk.valid().chars() {
            match c {
                '"' => out.push_str("\\\""),
                '\\' => out.push_str("\\\\"),
                '\n' => out.push_str("\\n"),
                '\r' => out.push_str("\\r"),
                '\t' => out.push_str("\\t"),
                '\u{8}' => out.push_str("\\b"),
                '\u{c}' => out.push_str("\\f"),
                ' '..='~' => out.push(c),
                _ => {
                    for unit in c.encode_utf16(&mut [0; 2]) {
                        let _ = write!(out, "\\u{unit:04x}");
                    }
                }
            }
        }
        for byte in chunk.invalid() {
            let _ = write!(out, "\\udc{byte:02x}");
        }
    }
    out.push('"');
    out
}

pub fn mtime_ns(m: &Metadata) -> i128 {
    m.mtime() as i128 * 1_000_000_000 + m.mtime_nsec() as i128
}

pub fn ctime_ns(m: &Metadata) -> i128 {
    m.ctime() as i128 * 1_000_000_000 + m.ctime_nsec() as i128
}

/// Every file below the root, sorted by path components.
/// Symbolic links to directories are not followed.
pub fn files(root: &Path, skip: &dyn Fn(&[u8]) -> bool) -> io::Result<Vec<PathBuf>> {
    fn walk(dir: &Path, rel: &Path, skip: &dyn Fn(&[u8]) -> bool, out: &mut Vec<PathBuf>) -> io::Result<()> {
        for entry in fs::read_dir(dir)? {
            let entry = entry?;
            let name = entry.file_name();
            if skip(name.as_bytes()) {
                continue;
            }
            let rel = rel.join(&name);
            if entry.file_type()?.is_dir() {
                walk(&entry.path(), &rel, skip, out)?;
            } else if entry.path().is_file() {
                out.push(rel);
            }
        }
        Ok(())
    }
    let mut out = Vec::new();
    walk(root, Path::new(""), skip, &mut out)?;
    out.sort_by(|a, b| a.components().map(|c| c.as_os_str()).cmp(b.components().map(|c| c.as_os_str())));
    Ok(out)
}

pub fn env_bytes(name: &str) -> Vec<u8> {
    std::env::var_os(name).unwrap_or_default().as_bytes().to_vec()
}

pub fn bytes(path: &Path) -> &[u8] {
    let name: &OsStr = path.as_os_str();
    name.as_bytes()
}

/// Text of a source file, with every line ending changed to a newline.
pub fn read_text(path: &Path) -> Result<String> {
    let data = fs::read(path).map_err(text)?;
    let data = String::from_utf8(data).map_err(text)?;
    Ok(if data.contains('\r') { data.replace("\r\n", "\n").replace('\r', "\n") } else { data })
}

/// Split into lines, keeping their endings.
pub fn split_lines(source: &str) -> Vec<&str> {
    let mut lines = Vec::new();
    let mut start = 0;
    for (i, c) in source.char_indices() {
        if matches!(c, '\n' | '\r' | '\u{b}' | '\u{c}' | '\u{1c}'..='\u{1e}' | '\u{85}' | '\u{2028}' | '\u{2029}') {
            lines.push(&source[start..i + c.len_utf8()]);
            start = i + c.len_utf8();
        }
    }
    if start < source.len() {
        lines.push(&source[start..]);
    }
    lines
}

/// Print the error of a command, if any, and return its exit status.
pub fn report(result: Result<()>) -> i32 {
    match result {
        Ok(()) => 0,
        Err(error) => {
            eprintln!("{error}");
            1
        }
    }
}

/// Size and times of a file: enough to notice that an installed file changed.
pub fn stamp(path: &Path) -> String {
    match fs::metadata(path) {
        Ok(m) => format!("{}:{}:{}", m.size(), mtime_ns(&m), ctime_ns(&m)),
        Err(_) => "missing".into(),
    }
}

pub fn find_program(name: &str) -> Option<PathBuf> {
    let paths = std::env::var_os("PATH")?;
    std::env::split_paths(&paths).map(|dir| dir.join(name)).find(|path| path.is_file())
}

/// Map a function over a list on several threads, keeping the order.
pub fn parallel<T: Sync, R: Send>(items: &[T], threads: usize, run: impl Fn(&T) -> R + Sync) -> Vec<R> {
    let next = std::sync::atomic::AtomicUsize::new(0);
    let mut results: Vec<(usize, R)> = std::thread::scope(|scope| {
        let threads: Vec<_> = (0..threads.max(1))
            .map(|_| {
                scope.spawn(|| {
                    let mut done = Vec::new();
                    loop {
                        let i = next.fetch_add(1, std::sync::atomic::Ordering::Relaxed);
                        let Some(item) = items.get(i) else { return done };
                        done.push((i, run(item)));
                    }
                })
            })
            .collect();
        threads.into_iter().flat_map(|t| t.join().unwrap()).collect()
    });
    results.sort_by_key(|(i, _)| *i);
    results.into_iter().map(|(_, result)| result).collect()
}

/// Half of the logical CPUs, so that the computer stays responsive.
pub fn workers() -> usize {
    std::thread::available_parallelism().map_or(1, |n| n.get().div_ceil(2)).min(4)
}
