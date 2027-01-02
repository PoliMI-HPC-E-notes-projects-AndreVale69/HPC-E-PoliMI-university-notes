//! Find the part of a document that can be precompiled, and adapt mylatexformat.
//!
//! This is a lexical check, not a TeX interpreter. A document can mark the end of
//! its static preamble; otherwise the preamble ends at \begin{document} and must
//! not contain primitives whose effect is lost in a format.
use crate::util::*;
use regex::Regex;
use std::io::Write;
use std::path::Path;

const MARKER: &str = r"\csname endofdump\endcsname";
const BEGIN: &str = r"\begin{document}";
/// Lines of the loader where the adaptations go. An unknown loader is refused.
const OPEN_HOOK: &str = r"\def\MYLATEX@opens {\let\MYLATEX@opens \@undefined}";
const DUMP_HOOK: &str = "   \\dump\n}% \\endofdump";
/// soul compares every highlighted character with its list of about 60 commands.
/// A letter or a punctuation mark is never one of them: add it at once. Only the
/// known definition is replaced, and the output does not change.
const SOUL: &str = include_str!("soul.tex");
/// Imakeidx opens its files when called: do that in the document, not in the dump.
const INDEX: &str = include_str!("index.tex");
/// A dump loses the deferred writes and colors that wait on the current page.
/// Keep them in a box and put them back when the document starts.
const PAGE: &str = include_str!("page.tex");
const UNSAFE: &str = concat!(
    r"\\(?:catcode|openout|write|read|openin|directlua|special|pdfximage|",
    r"pdfobj|dump|shipout|scantokens|endinput|csname|jobname|time|today|",
    r"day|month|year|input|include)\b"
);

pub fn boundary(source: &str, mode: &str) -> Option<(&'static str, String)> {
    let lines = split_lines(source);
    let find = |wanted: &str| -> Vec<usize> {
        let same = |line: &str| line.trim_end_matches(['\r', '\n']) == wanted;
        lines.iter().enumerate().filter(|(_, l)| same(l)).map(|(i, _)| i).collect()
    };
    let (markers, starts) = (find(MARKER), find(BEGIN));
    if mode == "off" {
        return None;
    }
    if markers.len() == 1 && starts.len() == 1 && markers[0] < starts[0] {
        return Some(("explicit", lines[..=markers[0]].concat()));
    }
    if !markers.is_empty() || mode != "auto" || starts.len() != 1 {
        return None;
    }
    let preamble = lines[..starts[0]].concat();
    let code: Vec<&str> = split_lines(&preamble)
        .into_iter()
        .map(|line| {
            let line = line.strip_suffix("\r\n").or_else(|| line.strip_suffix(is_break)).unwrap_or(line);
            let bytes = line.as_bytes();
            let end = (0..bytes.len()).find(|&i| bytes[i] == b'%' && (i == 0 || bytes[i - 1] != b'\\'));
            &line[..end.unwrap_or(line.len())]
        })
        .collect();
    let code = code.join("\n");
    let matches = |pattern: &str, text: &str| Regex::new(pattern).unwrap().is_match(text);
    if !matches(r"(?m)^[ \t]*\\documentclass(?:\s*\[|\s*\{)", &code) {
        return None;
    }
    let engine = Regex::new(r"(?im)^\s*%\s*!\s*TeX\s+program\s*=\s*(\S+)").unwrap();
    let pdftex = Regex::new(r"(?i)^pdf(?:la)?tex\b").unwrap();
    if engine.captures_iter(&preamble).any(|c| !pdftex.is_match(&c[1])) {
        return None;
    }
    if matches(UNSAFE, &code) || [r"\endofdump", BEGIN, r"\tikzexternalize"].iter().any(|s| code.contains(s)) {
        return None;
    }
    Some(("automatic", preamble + lines[starts[0]]))
}

fn is_break(c: char) -> bool {
    matches!(c, '\n' | '\r' | '\u{b}' | '\u{c}' | '\u{1c}'..='\u{1e}' | '\u{85}' | '\u{2028}' | '\u{2029}')
}

/// Write the loader used for a dump, without changing the installed one.
fn adapter(kind: &str, loader: &str, out: &str) -> Result<()> {
    let source = String::from_utf8(std::fs::read(loader).map_err(text)?).map_err(text)?;
    if source.matches(OPEN_HOOK).count() != 1 || source.matches(DUMP_HOOK).count() != 1 {
        return Err("Unrecognized mylatexformat stream or dump hook".into());
    }
    let automatic = kind == "automatic";
    let (index, page) = if automatic { (INDEX, PAGE) } else { ("", "") };
    let source = source
        .replace(OPEN_HOOK, &format!("{OPEN_HOOK}\n{SOUL}{index}"))
        .replace(DUMP_HOOK, &format!("   \\HPC@fastsoul\n{page}{DUMP_HOOK}"));
    std::fs::write(out, source).map_err(text)
}

/// TeX decompresses a format each time it starts. Store it uncompressed instead.
fn store(format: &str) -> Result<()> {
    use flate2::{read::GzDecoder, write::GzEncoder, Compression};
    let mut data = Vec::new();
    std::io::Read::read_to_end(&mut GzDecoder::new(std::fs::File::open(format).map_err(text)?), &mut data)
        .map_err(text)?;
    let temporary = format!("{format}.tmp");
    let mut out = GzEncoder::new(std::fs::File::create(&temporary).map_err(text)?, Compression::none());
    out.write_all(&data).and_then(|()| out.finish().map(drop)).map_err(text)?;
    std::fs::rename(temporary, format).map_err(text)
}

pub fn main(args: &[&str]) -> i32 {
    report(match args {
        ["adapter", kind, loader, out] => adapter(kind, loader, out),
        ["store", format] => store(format),
        [action @ ("kind" | "prefix"), mode @ ("explicit" | "auto" | "off"), source] => {
            let source = match read_text(Path::new(source)) {
                Ok(source) => source,
                Err(error) => return report(Err(error)),
            };
            let Some((kind, prefix)) = boundary(&source, mode) else { return 1 };
            let output = if *action == "kind" { format!("{kind}\n") } else { prefix };
            std::io::stdout().write_all(output.as_bytes()).map_err(text)
        }
        _ => Err("usage: latex-tools preamble kind|prefix explicit|auto|off main.tex | adapter kind loader out | store format".into()),
    })
}
