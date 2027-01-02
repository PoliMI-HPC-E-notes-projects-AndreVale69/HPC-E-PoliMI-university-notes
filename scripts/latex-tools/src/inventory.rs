//! List the main documents of the repository without compiling them.
use crate::util::*;
use regex::Regex;
use std::path::Path;
use std::process::Command;

fn list(root: &Path, json: bool) -> Result<()> {
    // Tracked sources only: no worktrees, previews or generated documents.
    let output = Command::new("git").arg("-C").arg(root).args(["ls-files", "-z", "--", "*.tex"])
        .output().map_err(text)?;
    if !output.status.success() {
        return Err(String::from_utf8_lossy(&output.stderr).into_owned());
    }
    let class = Regex::new(r"(?m)^[ \t]*\\documentclass(?:\s*\[|\s*\{)").unwrap();
    let include = Regex::new(r"(?m)^[ \t]*\\include\{([^{}]+)\}").unwrap();
    let mut rows = Vec::new();
    for name in String::from_utf8_lossy(&output.stdout).split('\0').filter(|n| !n.is_empty()) {
        let Ok(source) = read_text(&root.join(name)) else { continue };
        if class.is_match(&source) {
            let kind = crate::preamble::boundary(&source, "auto").map_or("none", |(kind, _)| kind);
            let figures = source.contains("prefix=tikz-cache/");
            rows.push((name.to_owned(), kind, figures, include.find_iter(&source).count()));
        }
    }
    if json {
        let rows: Vec<_> = rows.iter().map(|(path, kind, figures, includes)| {
            serde_json::json!({"path": path, "preamble": kind, "figure_cache": figures, "includes": includes})
        }).collect();
        println!("{}", serde_json::to_string_pretty(&rows).map_err(text)?);
        return Ok(());
    }
    println!("Cached preamble  Cached figures  Includes  Document");
    for (path, kind, figures, includes) in &rows {
        println!("{kind:<15}  {:<14}  {includes:>8}  {path}", if *figures { "yes" } else { "no" });
    }
    println!("\n{} documents", rows.len());
    Ok(())
}

pub fn main(args: &[&str]) -> i32 {
    report(match args {
        [] => list(Path::new("."), false),
        ["--json"] => list(Path::new("."), true),
        ["--json", root] => list(Path::new(root), true),
        [root] => list(Path::new(root), false),
        _ => Err("usage: latex-tools inventory [--json] [root]".into()),
    })
}
