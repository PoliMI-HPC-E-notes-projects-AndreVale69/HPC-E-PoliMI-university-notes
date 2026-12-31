//! Check cached builds against ordinary ones, in separate copies of the sources.
use crate::util::*;
use std::fs;
use std::path::{Path, PathBuf};
use std::process::{Command, Stdio};
use std::time::Instant;

fn output(command: &mut Command) -> Result<Vec<u8>> {
    let output = command.stderr(Stdio::piped()).output().map_err(|e| format!("{:?}: {e}", command.get_program()))?;
    if output.status.success() {
        Ok(output.stdout)
    } else {
        Err(format!("{:?} failed: {}", command.get_program(), String::from_utf8_lossy(&output.stderr)))
    }
}

/// Copy the tracked files of a document, without its PDF or any cache.
fn copy(root: &Path, folder: &Path, pdf: &Path, out: &Path) -> Result<()> {
    let names = output(Command::new("git").arg("-C").arg(root).args(["ls-files", "-z", "--"]).arg(folder))?;
    for name in String::from_utf8(names).map_err(text)?.split('\0').filter(|n| !n.is_empty()) {
        let name = Path::new(name);
        if name == pdf {
            continue;
        }
        let to = out.join(name.strip_prefix(folder).map_err(text)?);
        fs::create_dir_all(to.parent().ok_or("Unsupported path")?).map_err(text)?;
        fs::copy(root.join(name), to).map_err(text)?;
    }
    Ok(())
}

fn build(main: &Path, ordinary: bool, log: &Path) -> Result<f64> {
    let builder = std::env::var_os("LATEX_BUILDER").ok_or("Start the comparison with latex-tools.sh compare")?;
    let file = fs::File::create(log).map_err(text)?;
    let mut command = Command::new(builder);
    for (name, _) in std::env::vars_os() {
        let name = name.to_string_lossy();
        if name.starts_with("LATEX_") && name != "LATEX_TEXLIVE_BIN" && name != "LATEX_JOBS" {
            command.env_remove(&*name);
        }
    }
    if ordinary {
        command.env("LATEX_PREAMBLE", "off").env("LATEX_FIGURE_SCOPE", "off");
    }
    command.env("LATEX_FORCE", "1").arg("full").arg(main);
    command.stdout(file.try_clone().map_err(text)?).stderr(file);
    let start = Instant::now();
    if !command.status().map_err(text)?.success() {
        return Err(format!("The build failed: see {}", log.display()));
    }
    let failed = fs::read(log).map_err(text)?;
    if !ordinary && String::from_utf8_lossy(&failed).contains("using ordinary renderer") {
        return Err(format!("The cached build used the ordinary renderer: see {}", log.display()));
    }
    Ok(start.elapsed().as_secs_f64())
}

fn pages(pdf: &Path) -> Result<usize> {
    let info = output(Command::new("pdfinfo").arg(pdf))?;
    String::from_utf8_lossy(&info).lines().find_map(|l| l.strip_prefix("Pages:"))
        .and_then(|n| n.trim().parse().ok()).ok_or("Cannot count the pages".into())
}

/// Pages that differ, and whether the text is the same.
fn differences(a: &Path, b: &Path, dpi: u32) -> Result<(usize, Vec<usize>, bool)> {
    let count = pages(a)?;
    if pages(b)? != count {
        return Err(format!("{count} pages in the ordinary build, {} in the cached one", pages(b)?));
    }
    let page = |pdf: &Path, n: usize| {
        let n = n.to_string();
        output(Command::new("pdftoppm").args(["-r", &dpi.to_string(), "-f", &n, "-l", &n]).arg(pdf))
    };
    let numbers: Vec<usize> = (1..=count).collect();
    let mut different = Vec::new();
    for (n, same) in numbers.iter().zip(parallel(&numbers, workers(), |n| Ok::<_, String>(page(a, *n)? == page(b, *n)?))) {
        if !same? {
            different.push(*n);
        }
    }
    let words = |pdf: &Path| output(Command::new("pdftotext").arg("-layout").arg(pdf).arg("-"));
    Ok((count, different, words(a)? == words(b)?))
}

struct Work(PathBuf);

fn compare(main: &str, warm: usize, dpi: u32) -> Result<()> {
    let main = fs::canonicalize(main).map_err(text)?;
    let folder = main.parent().ok_or("Unsupported path")?;
    let root = output(Command::new("git").arg("-C").arg(folder).args(["rev-parse", "--show-toplevel"]))?;
    let root = PathBuf::from(String::from_utf8(root).map_err(text)?.trim_end());
    let relative = folder.strip_prefix(&root).map_err(text)?;
    let name = main.file_name().ok_or("Unsupported path")?;
    let work = Work(std::env::temp_dir().join(format!("latex-compare.{}", std::process::id())));
    fs::create_dir(&work.0).map_err(text)?;
    let result = (|| {
        let documents = ["ordinary", "cached"].map(|kind| work.0.join(kind).join("notes"));
        for document in &documents {
            copy(&root, relative, &relative.join(name).with_extension("pdf"), document)?;
        }
        let mut equal = true;
        for run in 0..=warm {
            let label = if run == 0 { "from scratch".into() } else { format!("rebuild {run}") };
            let mut times = [0.0; 2];
            // Alternate the order, so that neither side always runs first.
            for i in if run % 2 == 0 { [0, 1] } else { [1, 0] } {
                times[i] = build(&documents[i].join(name), i == 0, &work.0.join(format!("{run}-{i}.log")))?;
            }
            let pdf = documents.each_ref().map(|d| d.join(name).with_extension("pdf"));
            let (count, different, words) = differences(&pdf[0], &pdf[1], dpi)?;
            equal &= different.is_empty() && words;
            println!("{label}: ordinary {:.1} s, cached {:.1} s; {}/{count} pages identical, text {}{}",
                times[0], times[1], count - different.len(), if words { "identical" } else { "DIFFERENT" },
                if different.is_empty() { String::new() } else { format!(", different pages {different:?}") });
        }
        if equal { Ok(()) } else { Err("The outputs differ".to_owned()) }
    })();
    match result {
        Ok(()) => fs::remove_dir_all(&work.0).map_err(text),
        Err(error) => Err(format!("{}: {error}\nBuilds kept in {}", main.display(), work.0.display())),
    }
}

pub fn main(args: &[&str]) -> i32 {
    let (mut warm, mut dpi, mut main) = (1, 100, None);
    let mut args = args.iter();
    while let Some(arg) = args.next() {
        let mut number = || args.next().and_then(|v| v.parse::<u32>().ok());
        match (*arg, main) {
            ("--warm-runs", _) => match number() {
                Some(n) => warm = n as usize,
                None => return usage(),
            },
            ("--dpi", _) => match number() {
                Some(n) if (36..=600).contains(&n) => dpi = n,
                _ => return usage(),
            },
            (file, None) if !file.starts_with('-') => main = Some(file),
            _ => return usage(),
        }
    }
    match main {
        Some(main) => report(compare(main, warm, dpi)),
        None => usage(),
    }
}

fn usage() -> i32 {
    eprintln!("usage: latex-tools.sh compare [--warm-runs N] [--dpi N] main.tex");
    2
}
