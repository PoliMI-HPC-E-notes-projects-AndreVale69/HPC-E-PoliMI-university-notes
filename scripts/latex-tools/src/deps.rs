//! The files read while dumping a precompiled preamble.
use crate::util::*;
use sha2::{Digest, Sha256};
use std::collections::BTreeSet;
use std::io::ErrorKind;
use std::path::{Path, PathBuf};
use std::process::Command;

pub fn fingerprint(manifest: &Path) -> Result<String> {
    if !manifest.is_file() {
        return Ok("no-format-dependency-manifest-v1".into());
    }
    let entries: Vec<(String, String)> =
        serde_json::from_slice(&std::fs::read(manifest).map_err(text)?).map_err(text)?;
    let mut hash = Sha256::new();
    let mut feed = |line: String| {
        hash.update(line.as_bytes());
        hash.update(b"\n");
    };
    feed(json(b"format-dependency-manifest-v1"));
    for (mode, name) in &entries {
        let path = Path::new(name);
        let start = format!("[{},{}", json(mode.as_bytes()), json(name.as_bytes()));
        if mode == "platform-probe" {
            let probe = Command::new("uname").arg("-s").output().ok().filter(|o| o.status.success());
            feed(match (probe, hash_file(path)) {
                (Some(probe), Ok(digest)) => {
                    let system = json(probe.stdout.trim_ascii());
                    format!("{start},{system},{system},\"{digest}\"]")
                }
                _ => format!("{start},\"probe unavailable\"]"),
            });
            continue;
        }
        let line = std::fs::metadata(path).and_then(|m| match mode.as_str() {
            "local" => hash_file(path).map(|digest| format!("{start},\"{digest}\"]")),
            "external" => Ok(format!("{start},{},{}]", std::os::unix::fs::MetadataExt::size(&m), mtime_ns(&m))),
            _ => Err(std::io::Error::other("Unknown dependency scope")),
        });
        feed(match line {
            Ok(line) => line,
            Err(e) if e.kind() == ErrorKind::NotFound => format!("{start},\"missing\"]"),
            Err(e) => return Err(text(e)),
        });
    }
    for name in ["TEXINPUTS", "TEXMFCNF", "TEXMFHOME", "TEXMFLOCAL",
                 "TEXMFSYSVAR", "TEXMFSYSCONFIG", "TEXMFVAR", "TEXMFCONFIG"] {
        feed(format!("[\"{name}\",{}]", json(&env_bytes(name))));
    }
    Ok(hex(&hash.finalize()))
}

/// Turn the recorder file of a dump into a list of dependencies.
fn capture(main: &str, recorder: &str, out: &str, loader: Option<&str>) -> Result<()> {
    let cwd = std::env::current_dir().and_then(std::fs::canonicalize).map_err(text)?;
    let resolve = |name: &str| {
        let path = cwd.join(name);
        std::fs::canonicalize(&path).unwrap_or(path)
    };
    let root = resolve(main);
    let loader = loader.map(resolve);
    let recorder = std::fs::read(recorder).map_err(text)?;
    let recorder = String::from_utf8(recorder).map_err(text)?;
    let inputs: BTreeSet<PathBuf> =
        recorder.lines().filter_map(|l| l.strip_prefix("INPUT ")).map(resolve).collect();
    // ifplatform v0.4a writes uname -s to <jobname>.w18, reads it and deletes it.
    // Accept only that missing file, and only for the recognized package.
    let probe = root.with_extension("w18");
    let providers: Vec<&PathBuf> =
        inputs.iter().filter(|p| p.ends_with("ifplatform.sty") && p.is_file()).collect();
    let mut known_probe = None;
    if let ([provider], true) = (&providers[..], cfg!(target_os = "linux")) {
        let code = String::from_utf8_lossy(&std::fs::read(provider).map_err(text)?).into_owned();
        if [r"\edef\ip@file{\jobname.w18}", r#"\ShellEscape{uname -s > "\ip@file"}"#,
            r"\CatchFileDef\@tempa{\ip@file}{}", r#"\ShellEscape{rm -- "\ip@file"}"#]
            .iter().all(|token| code.contains(token)) {
            known_probe = Some(*provider);
        }
    }
    let mut entries = BTreeSet::new();
    for path in &inputs {
        // The root is keyed by its preamble, the loader by the code generating it.
        if *path == root || Some(path) == loader.as_ref() {
            continue;
        }
        let name = |path: &Path| path.to_str().map(str::to_owned).ok_or("Unsupported file name");
        if !path.is_file() {
            match known_probe {
                Some(provider) if *path == probe => entries.insert(("platform-probe", name(provider)?)),
                _ => return Err(format!("Recorded dependency is missing: {}", path.display())),
            };
        } else if let Ok(local) = path.strip_prefix(&cwd) {
            entries.insert(("local", name(local)?));
        } else {
            entries.insert(("external", name(path)?));
        }
    }
    if entries.is_empty() {
        return Err("No recorded format dependencies".into());
    }
    std::fs::write(out, serde_json::to_string(&entries).map_err(text)? + "\n").map_err(text)
}

pub fn main(args: &[&str]) -> i32 {
    report(match args {
        ["fingerprint", manifest] => fingerprint(Path::new(manifest)).map(|value| println!("{value}")),
        ["capture", main, recorder, out] => capture(main, recorder, out, None),
        ["capture", main, recorder, out, loader] => capture(main, recorder, out, Some(loader)),
        _ => Err("usage: latex-tools deps fingerprint inputs.json | capture main.tex main.fls inputs.json [loader]".into()),
    })
}
