//! Find the \include files that one named TikZ figure needs.
//!
//! A TikZ externalization worker typesets the whole document to produce a single
//! figure. An \includeonly declaration limits it to the section holding the figure,
//! plus every earlier section that changes TeX state outside a group (macros,
//! colors, TikZ styles, ...). The counters of the skipped sections come from the
//! checkpoints in their aux files, written to the private aux file of the worker.
//!
//! This is a lexical check, not a TeX interpreter. In any unclear case it fails and
//! the caller must typeset the whole document.
use crate::util::*;
use regex::Regex;
use std::fs;
use std::path::{Component, Path, PathBuf};

const MARKER: &str = r"\csname endofdump\endcsname";
const GLOBAL: &str = concat!(
    r"^\\(?:global|gdef|xdef|newcounter|newtheorem|newsavebox|newlength|newif|",
    r"globalcolorstrue|usetikzlibrary|usepgfplotslibrary|usepgflibrary|",
    r"pgfplotsset|AtBeginDocument|AddToHook|makeatletter|",
    r"g@addto@macro|newtcolorbox|newtcblisting|tcbuselibrary)$"
);
const LOCAL: &str = concat!(
    r"^\\(?:tikzset|tikzstyle|pgfkeys|pgfqkeys|tikzexternal\w+|(?:re)?newcommand|",
    r"providecommand|DeclareRobustCommand|DeclareMathOperator|",
    r"(?:New|Renew|Provide|Declare)\w*Command\w*|(?:re)?newenvironment|",
    r"(?:New|Renew|Provide|Declare)DocumentEnvironment|e?def|let|",
    r"definecolor|providecolor|colorlet|color|pagecolor|sethlcolor|",
    r"lstset|lstdefinestyle|lstdefinelanguage|tcbset|setlength|addtolength|",
    r"settowidth|settoheight|settodepth|setbox|sbox|savebox|captionsetup|",
    r"tdplotset\w+|pgfmath\w+|pgfdeclare\w+|pgfset\w+|",
    r"setlist|graphicspath|DeclareGraphics\w+|hypersetup|selectlanguage|",
    r"fontsize|selectfont|tiny|scriptsize|footnotesize|small|large|Large|",
    r"LARGE|huge|Huge|normalsize|bfseries|itshape|ttfamily|sffamily|",
    r"tikzwidth|tikzheight|tikzsize|catcode|expandafter|csname)$"
);

struct Patterns {
    safe: Regex,
    include: Regex,
    input: Regex,
    named: Regex,
    verbatim: Regex,
    inline: Regex,
    global: Regex,
    local: Regex,
    token: Regex,
    checkpoint: Regex,
}

impl Patterns {
    fn new() -> Self {
        let re = |pattern: &str| Regex::new(pattern).unwrap();
        Patterns {
            safe: re(r"^[A-Za-z0-9_./-]+$"),
            include: re(r"\\include\s*\{([^}]*)\}"),
            input: re(r"\\(?:input|subfile|import|subimport)\b\s*(?:\{([^}]*)\})?"),
            named: re(r"\\tikzsetnextfilename\s*\{([^}]*)\}"),
            verbatim: re(r"\\begin\{(lstlisting|verbatim\*?|Verbatim|minted|comment)\}"),
            inline: re(r"\\(?:lstinline|verb)\*?(?:\[[^\]]*\])?(\{[^{}]*\}|[^\sA-Za-z{\[*])"),
            global: re(GLOBAL),
            local: re(LOCAL),
            token: re(r"(?s)\\begin\s*\{[^}]*\}|\\end\s*\{[^}]*\}|\\\[|\\\]|\\[A-Za-z@]+|\\.|[{}]"),
            checkpoint: re(r"^\\@setckpt\{[^}]*\}\{\n(?:\\setcounter\{[^{}]+\}\{-?\d+\}\n)+\}\n?$"),
        }
    }

    fn clean(&self, source: &str) -> String {
        let mut text = String::with_capacity(source.len());
        let mut at = 0;
        let mut search = 0;
        while let Some(m) = self.verbatim.captures_at(source, search) {
            let begin = m.get(0).unwrap();
            let end = format!(r"\end{{{}}}", &m[1]);
            match source[begin.end()..].find(&end) {
                Some(i) => {
                    text.push_str(&source[at..begin.start()]);
                    text.push(' ');
                    at = begin.end() + i + end.len();
                    search = at;
                }
                None => search = begin.end(),
            }
        }
        text.push_str(&source[at..]);
        let lines: Vec<&str> = text.split('\n').map(without_comment).collect();
        let source = lines.join("\n");

        let mut text = String::with_capacity(source.len());
        let (mut at, mut search) = (0, 0);
        while let Some(m) = self.inline.captures_at(&source, search) {
            let (start, mut end) = (m.get(0).unwrap().start(), m.get(0).unwrap().end());
            if !m[1].starts_with('{') {
                let line = source[end..].split('\n').next().unwrap();
                match line.find(&m[1]) {
                    Some(i) => end += i + m[1].len(),
                    None => {
                        search = start + 1;
                        continue;
                    }
                }
            }
            text.push_str(&source[at..start]);
            text.push(' ');
            at = end;
            search = end;
        }
        text.push_str(&source[at..]);
        text
    }

    /// Return the text of a file together with everything it inputs.
    fn read(&self, root: &Path, name: &str, seen: &[PathBuf]) -> Result<String> {
        if !self.safe.is_match(name) || Path::new(name).components().any(|c| c == Component::ParentDir) {
            return Err(format!("unsupported path {name}"));
        }
        let mut path = root.join(format!("{name}.tex"));
        if !path.is_file() {
            path = root.join(name);
        }
        let path = fs::canonicalize(path)
            .ok()
            .filter(|p| p.is_file() && p.starts_with(root) && !seen.contains(p))
            .ok_or(format!("cannot resolve {name}"))?;
        let source = self.clean(&read_text(&path)?);
        let mut seen = seen.to_vec();
        seen.push(path);
        let mut text = String::with_capacity(source.len());
        let mut at = 0;
        for m in self.input.captures_iter(&source) {
            let inner = m.get(1).filter(|i| !i.is_empty()).ok_or(format!("dynamic input in {name}"))?;
            text.push_str(&source[at..m.get(0).unwrap().start()]);
            text.push_str(&self.read(root, inner.as_str(), &seen)?);
            at = m.get(0).unwrap().end();
        }
        text.push_str(&source[at..]);
        Ok(text)
    }

    /// Tell whether a section may leave definitions behind for the next ones.
    fn changes_state(&self, text: &str) -> bool {
        let mut depth = 0;
        for token in self.token.find_iter(text).map(|m| m.as_str()) {
            let closes = |t: &str| t.strip_prefix(r"\end").is_some_and(|r| r.trim_start().starts_with('{'));
            if self.global.is_match(token) {
                return true;
            }
            if token == "{" || token.starts_with(r"\begin") || token == r"\[" {
                depth += 1;
            } else if token == "}" || token == r"\]" || closes(token) {
                depth -= 1;
                if depth < 0 {
                    return true;
                }
            } else if depth == 0 && self.local.is_match(token) {
                return true;
            }
        }
        depth != 0
    }

    /// Extract the \@setckpt block that ends a complete section aux file.
    fn checkpoint(&self, root: &Path, section: &str) -> Result<String> {
        let text = read_text(&root.join(format!("{section}.aux")))
            .map_err(|_| format!("no checkpoint for {section}"))?;
        let block = text.rfind(&format!("\\@setckpt{{{section}}}{{")).map_or("", |i| &text[i..]);
        if self.checkpoint.is_match(block) {
            Ok(block.into())
        } else {
            Err(format!("incomplete checkpoint for {section}"))
        }
    }
}

fn without_comment(line: &str) -> &str {
    let mut escaped = false;
    for (i, b) in line.bytes().enumerate() {
        if b == b'%' && !escaped {
            return &line[..i];
        }
        escaped = b == b'\\' && !escaped;
    }
    line
}

/// The sections to typeset and the checkpoints of the skipped ones.
fn scope(p: &Patterns, root: &Path, stem: &str, figure: &str) -> Result<(Vec<String>, String)> {
    let main = p.clean(&read_text(&root.join(format!("{stem}.tex")))?);
    let body = main.split_once(r"\begin{document}").map_or("", |(_, body)| body);
    let sections: Vec<&str> = p.include.captures_iter(body).map(|c| c.get(1).unwrap().as_str()).collect();
    let mut unique = sections.clone();
    unique.sort_unstable();
    unique.dedup();
    if sections.is_empty() || unique.len() != sections.len() {
        return Err("no usable \\include list".into());
    }
    if sections.iter().any(|s| !p.safe.is_match(s) || s.ends_with(".tex")) {
        return Err("unsupported \\include name".into());
    }
    if p.named.is_match(body) {
        return Err("named figure in the main file".into());
    }
    let mut texts = Vec::new();
    let mut owners = Vec::new();
    for (i, name) in sections.iter().enumerate() {
        // LaTeX ignores a missing \include file, and so does this check.
        if !root.join(format!("{name}.tex")).is_file() {
            texts.push(None);
            continue;
        }
        let text = p.read(root, name, &[])?;
        owners.extend(p.named.captures_iter(&text).filter(|c| &c[1] == figure).map(|_| i));
        texts.push(Some(text));
    }
    let [owner] = owners[..] else {
        return Err("the figure name is not used exactly once".into());
    };
    let mut needed = Vec::new();
    let mut checkpoints = String::new();
    for (name, text) in sections.iter().zip(&texts).take(owner) {
        let Some(text) = text else { continue };
        if p.changes_state(text) {
            needed.push(name.to_string());
        } else {
            checkpoints += &p.checkpoint(root, name)?;
        }
    }
    needed.push(sections[owner].to_string());
    Ok((needed, checkpoints))
}

/// Split the document just before \tikzexternalize.
///
/// That command decides whether TeX runs as a figure worker, so it must stay out
/// of the worker format. Everything before it can be precompiled, in order.
fn split(source: &str) -> Result<(&str, &str)> {
    let command = Regex::new(r"(?m)^\\tikzexternalize\b").unwrap();
    let found: Vec<usize> = command.find_iter(source).map(|m| m.start()).collect();
    match (&found[..], source.find(&format!("\n{MARKER}\n"))) {
        ([at], Some(marker)) if *at <= marker => Ok(source.split_at(*at)),
        _ => Err("unsupported preamble".into()),
    }
}

pub fn main(args: &[&str]) -> i32 {
    let (stem, figure, aux, worker) = match args {
        [stem, figure, aux] => (stem, figure, aux, None),
        [stem, figure, aux, worker] => (stem, figure, aux, Some(worker)),
        _ => {
            eprintln!("usage: latex-tools scope main-stem figure-name worker.aux [worker.tex]");
            return 1;
        }
    };
    let run = || -> Result<String> {
        let root = std::env::current_dir().and_then(fs::canonicalize).map_err(text)?;
        let (needed, checkpoints) = scope(&Patterns::new(), &root, stem, figure)?;
        let only = format!("\\includeonly{{{}}}", needed.join(","));
        if let Some(worker) = worker {
            let source = read_text(&root.join(format!("{stem}.tex")))?;
            let (before, after) = split(&source)?;
            let code = format!("{before}{MARKER}\n\\def\\tikzexternalrealjob{{{stem}}}{only}\n{after}");
            fs::write(worker, code).map_err(text)?;
        }
        fs::write(aux, format!("\\relax \n{checkpoints}")).map_err(text)?;
        Ok(only)
    };
    match run() {
        Ok(only) => {
            println!("{only}");
            0
        }
        Err(error) => {
            eprintln!("TikZ: typesetting the whole document for {figure}: {error}");
            1
        }
    }
}

/// Count the named figures that have no image yet.
fn missing(stem: &str) -> Result<usize> {
    let p = Patterns::new();
    let root = std::env::current_dir().and_then(fs::canonicalize).map_err(text)?;
    let main = p.clean(&read_text(&root.join(format!("{stem}.tex")))?);
    let mut count = 0;
    for section in p.include.captures_iter(&main) {
        let Ok(text) = p.read(&root, &section[1], &[]) else { continue };
        count += p.named.captures_iter(&text)
            .filter(|c| !root.join(format!("tikz-cache/{}.pdf", &c[1])).is_file())
            .count();
    }
    Ok(count)
}

pub fn figures(args: &[&str]) -> i32 {
    // mylatexformat resumes on the line that follows the first marker.
    report(match args {
        ["split", source, out] => read_text(Path::new(source)).and_then(|source| {
            let (before, after) = split(&source)?;
            fs::write(out, format!("{before}{MARKER}\n\n{after}")).map_err(text)
        }),
        ["discover", source, out] => read_text(Path::new(source)).and_then(|source| {
            split(&source)?;
            let line = format!("{MARKER}\n");
            let (before, after) = source.split_once(&line).ok_or("unsupported preamble")?;
            let code = r"\AtBeginDocument{\tikzset{external/mode=list and make}}";
            fs::write(out, format!("{before}{line}{code}\n{after}")).map_err(text)
        }),
        ["missing", stem] => missing(stem).map(|count| println!("{count}")),
        _ => Err("usage: latex-tools figures split|discover main.tex out.tex | missing main-stem".into()),
    })
}
