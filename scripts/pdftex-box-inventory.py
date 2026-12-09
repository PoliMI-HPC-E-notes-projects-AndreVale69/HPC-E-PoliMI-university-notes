#!/usr/bin/env python3
"""Read-only lexical inventory of native-box research candidates.

The classification prioritizes experiments; no result authorizes caching.
TeX expansion, catcodes, styles, reachability and ambient state are not
interpreted. Scan tracked sources, not generated or untracked artifacts.
"""
import argparse
from collections import Counter
import hashlib
import json
from pathlib import Path
import re
import subprocess as sp
import sys

ENV = re.compile(r"\\(begin|end)\s*\{(tikzpicture|quantikz|quantikzcd)\}")
VERBATIM = {"verbatim", "verbatim*", "lstlisting", "minted", "Verbatim"}
VERBATIM_START = re.compile(r"\\begin\s*\{(" + "|".join(
    re.escape(n) for n in sorted(VERBATIM)) + r")\}")
VERB = re.compile(r"\\verb\*?(?![A-Za-z])")
COMMAND = re.compile(r"\\([A-Za-z@]+|[^\n])")
NAME = re.compile(r"\\tikzsetnextfilename\s*\{([A-Za-z0-9_.-]+)\}")
LAYOUT = {"linewidth", "textwidth", "columnwidth", "paperwidth", "textheight",
          "hsize", "vsize", "baselineskip", "parindent", "parskip", "pagetotal",
          "tikzwidth", "tikzheight", "pgflinewidth", "thepage"}
STATE = {"label", "ref", "eqref", "pageref", "autoref", "autopageref", "cref",
         "cite", "arabic", "roman", "alph", "value", "the", "stepcounter",
         "refstepcounter", "setcounter", "addtocounter", "today", "time",
         "pdfelapsedtime", "pdfuniformdeviate", "pdfrandomseed", "pgfmathsetseed",
         "write", "openout", "read", "catcode", "global", "gdef", "xdef", "edef",
         "def", "newcommand", "renewcommand", "csname", "if", "ifnum", "ifdim"}
FILES = {"input", "include", "includegraphics", "pgfplotstableread", "pgfimage",
         "pgfplotstabletypeset", "addplot", "addplot3", "ShellEscape", "write18"}
CONTEXT = {"tikzset", "pgfkeys", "tikzstyle", "tikzexternaldisable", "tikzexternalenable",
           "tikzexternalize", "tikzsetnextfilename", "tikzwidth", "tikzheight",
           "small", "footnotesize", "scriptsize", "tiny", "large", "Large", "LARGE",
           "huge", "Huge", "normalsize", "fontsize", "selectfont", "color", "sffamily",
           "ttfamily", "rmfamily", "bfseries", "itshape", "setlength", "addtolength"}
# Small allowlist of commands for prioritization only. A permitted macro may
# still be redefined elsewhere, and TikZ keys can execute arbitrary code.
COMMON = set(("begin end draw node path fill filldraw coordinate matrix clip shade "
              "foreach scope pgfmathsetmacro pgfmathtruncatemacro pgfmathparse "
              "lstick rstick gate ctrl targ qw wire qwbundle meter meterD "
              "swap control slice gategroup setwiretype "
              "ket bra braket text mathrm mathbf mathcal mathsf mathbb operatorname "
              "frac dfrac tfrac sqrt cdot times otimes oplus pm le ge neq "
              "alpha beta gamma delta theta phi psi lambda pi sigma epsilon "
              "left right langle rangle vert ldots cdots dots infty "
              "textbf textit sffamily ttfamily rmfamily bfseries itshape "
              "small footnotesize scriptsize tiny large Large "
              "quad qquad hspace vspace phantom vphantom hphantom "
              "displaystyle scriptstyle textstyle color textcolor "
              "overline hat vec dagger boldsymbol").split())


def masked(text):
    """Mask comments and common literal-code constructs, preserving offsets."""
    result = list(text)
    def blank(start, end):
        for i in range(start, end):
            if text[i] not in "\r\n":
                result[i] = " "
    i = 0
    issues = []
    while i < len(text):
        c = text[i]
        if c == "%":
            end = text.find("\n", i)
            end = len(text) if end < 0 else end
            blank(i, end)
            i = end
        elif c == "\\":
            env = VERBATIM_START.match(text, i)
            verb = VERB.match(text, i)
            if env:
                end_token = r"\end{" + env[1] + "}"
                end = text.find(end_token, env.end())
                if end < 0:
                    issues.append("unterminated_literal_environment")
                    blank(i, len(text))
                    break
                end += len(end_token)
                blank(i, end)
                i = end
            elif verb and verb.end() < len(text):
                delim = text[verb.end()]
                end = text.find(delim, verb.end()+1)
                newline = text.find("\n", verb.end())
                if delim.isspace() or end < 0 or (newline >= 0 and end > newline):
                    issues.append("unsupported_inline_verbatim")
                    end = len(text) if newline < 0 else newline
                else:
                    end += 1
                blank(i, end)
                i = end
            else:
                # A control symbol consumes the next character, so \% is
                # literal while \\% begins a comment after the line break macro.
                token = COMMAND.match(text, i)
                i = token.end() if token else i+1
        else:
            i += 1
    return "".join(result), sorted(set(issues))


def inspect(source, path):
    text, issues = masked(source)
    stack, spans = [], []
    for token in COMMAND.finditer(text):
        if token[1] not in ("begin", "end"):
            continue
        m = ENV.match(text, token.start())
        if m is None:
            continue
        if m[1] == "begin":
            stack.append(m)
        elif not stack or stack[-1][2] != m[2]:
            issues.append("unmatched_figure_environment")
            stack.clear()
        else:
            start = stack.pop()
            if stack:
                issues.append("nested_figure_environment")
            else:
                spans.append((start, m))
    if stack:
        issues.append("unterminated_figure_environment")
    # These are file-level ambiguity flags, not a proof of TeX syntax.
    if re.search(r"\\(?:catcode|scantokens|endlinechar|escapechar)\b", text):
        issues.append("lexical_context_changes")
    rows = []
    for start, end in spans:
        left, right = start.start(), end.end()
        region = text[left:right]
        commands = {m[1] for m in COMMAND.finditer(region) if m[1].isalpha() or "@" in m[1]}
        # A bounded lookback is a risk hint only, never a context boundary.
        preceding = text[max(0, left-600):left]
        preceding = re.split(r"\\end\s*\{(?:tikzpicture|quantikz|quantikzcd)\}", preceding)[-1]
        before = {m[1] for m in COMMAND.finditer(preceding)}
        names = list(NAME.finditer(preceding))
        reasons = set(issues)
        for label, group in (("layout_dependency", LAYOUT), ("dynamic_state", STATE),
                             ("file_or_data_input", FILES)):
            if commands & group:
                reasons.add(label)
        ambient = (before & (CONTEXT | LAYOUT | STATE)) - {"tikzsetnextfilename"}
        if ambient:
            reasons.add("preceding_context_hint")
        unknown = sorted(commands - COMMON - LAYOUT - STATE - FILES - CONTEXT)
        if unknown:
            reasons.add("unreviewed_commands")
        if re.search(r"\b(?:remember picture|overlay|current page|random|external/system call)\b", region):
            reasons.add("cross_picture_or_dynamic_key")
        snippet = source[left:right]
        rows.append({"path": path, "line_start": source.count("\n", 0, left)+1,
                     "line_end": source.count("\n", 0, right)+1,
                     "kind": start[2], "name_hint": names[-1][1] if names else None,
                     "sha256": hashlib.sha256(snippet.encode()).hexdigest(),
                     "source_bytes": len(snippet.encode()),
                     "classification": "review" if reasons else "simple_candidate",
                     "reasons": sorted(reasons), "unreviewed_commands": unknown,
                     "preceding_context_commands": sorted(ambient)})
    return rows, sorted(set(issues))


def scan(root):
    paths = sp.check_output(["git", "-C", str(root), "ls-files", "-z", "--", "*.tex"])
    figures, files, errors = [], {}, []
    for path in sorted(set(paths.decode("utf-8").split("\0")) - {""}):
        p = root / path
        if p.is_symlink() or not p.is_file() or not p.resolve().is_relative_to(root):
            errors.append({"path": path, "reason": "missing_or_unsupported_source"})
            continue
        try:
            raw = p.read_bytes()
            rows, issues = inspect(raw.decode("utf-8"), path)
        except (OSError, UnicodeError) as error:
            errors.append({"path": path, "reason": str(error)})
            continue
        files[path] = hashlib.sha256(raw).hexdigest()
        figures.extend(rows)
        if issues:
            errors.append({"path": path, "reason": issues})
    summary = {}
    for row in figures:
        course = row["path"].split("/")[0]
        counts = summary.setdefault(course, Counter())
        counts[row["kind"]] += 1
        counts[row["classification"]] += 1
    return {"version": 1, "kind": "lexical-research-inventory",
            "inventory_sha256": hashlib.sha256(Path(__file__).read_bytes()).hexdigest(),
            "revision": sp.check_output(["git", "-C", str(root), "rev-parse", "HEAD"],
                                        text=True).strip(),
            "tracked_files": len(files), "source_sha256": files,
            "figures": figures, "issues": errors,
            "summary": {k: dict(v) for k,v in sorted(summary.items())}}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--root", type=Path, default=Path(__file__).resolve().parents[1])
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    root, out = args.root.resolve(), args.output.resolve()
    if out.exists() or out.is_relative_to(root):
        parser.error("Use a new report outside the repository")
    report = scan(root)
    with out.open("x") as stream:
        json.dump(report, stream, indent=2, sort_keys=True)
        stream.write("\n")
    print(f"Scanned {report['tracked_files']} tracked TeX files; found {len(report['figures'])} figure environments")
    for course, counts in report["summary"].items():
        print(course, counts)
    print("Source issues:", len(report["issues"]), "(research hints only)")


if __name__ == "__main__":
    main()
