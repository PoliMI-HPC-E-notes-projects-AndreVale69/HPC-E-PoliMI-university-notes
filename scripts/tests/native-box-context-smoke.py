#!/usr/bin/env python3
"""Demonstrate why arbitrary body graphics cannot safely move into INITEX."""
import argparse
import importlib.util
import os
from pathlib import Path
import subprocess as sp
import sys
import tempfile

SCRIPTS = Path(__file__).resolve().parents[1]
spec = importlib.util.spec_from_file_location("fixture", Path(__file__).with_name("native-box-format-smoke.py"))
fixture = importlib.util.module_from_spec(spec)
spec.loader.exec_module(fixture)

PICTURE = r"\begin{tikzpicture}\node[draw] at (0,0) {%s};\end{tikzpicture}"
CASES = (
    ("independent", "", "", PICTURE % "Fixed label", True),
    ("macro", r"\newcommand{\diagramlabel}{Old}", r"\renewcommand{\diagramlabel}{New}",
     PICTURE % r"\diagramlabel", False),
    ("font", "", r"\Large", PICTURE % "Fixed label", False),
    ("counter", r"\newcounter{diagram}", r"\setcounter{diagram}{7}",
     PICTURE % r"\arabic{diagram}", False),
    ("style", r"\tikzset{diagram style/.style={blue}}",
     r"\tikzset{diagram style/.style={red}}",
     r"\begin{tikzpicture}\draw[diagram style,line width=2pt] (0,0)--(2,1);\end{tikzpicture}", False),
)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", type=Path, help="Retain diagnostic PDFs in a new directory")
    args = parser.parse_args()
    env = dict(os.environ, SOURCE_DATE_EPOCH="1780000000", FORCE_SOURCE_DATE="1")
    with tempfile.TemporaryDirectory(prefix="native-box-context-") as tmp:
        root = Path(tmp)
        if args.output:
            out = args.output.resolve()
            if out.exists() or out.is_relative_to(SCRIPTS.parent):
                parser.error("Use a new diagnostic directory outside the repository")
            out.mkdir(parents=True)
            root = out

        def run(*cmd):
            result = sp.run(cmd, cwd=root, env=env, stdout=sp.PIPE,
                            stderr=sp.STDOUT, timeout=120)
            if result.returncode:
                raise RuntimeError(f"{cmd}: {result.stdout.decode(errors='replace')[-3000:]}")
            return result.stdout

        installed = run("kpsewhich", "mylatexformat.ltx").decode().strip()
        run(sys.executable, str(SCRIPTS / "latex-preamble.py"), "adapter", installed, "loader.ltx")
        loader = root / "loader.ltx"
        data = loader.read_bytes()
        if data.count(fixture.HOOK) != 1:
            raise ValueError("Unrecognized format dump hook")
        loader.write_bytes(data.replace(fixture.HOOK, fixture.STARTUP + fixture.HOOK, 1))
        for name, setup, body_change, picture, expected_equal in CASES:
            preamble = fixture.PREAMBLE + setup + "\n"
            def source(content):
                return ("\\begin{document}\n" + body_change + "\n" +
                        content + "\\par\n\\end{document}\n")
            stock, cached = name + "-stock", name + "-cached"
            (root / (stock + ".tex")).write_text(preamble + source(picture))
            (root / (cached + ".tex")).write_text(
                preamble + fixture.definition("hpcBox", picture, True) +
                "\\csname endofdump\\endcsname\n" + source(r"\leavevmode\copy\hpcBox{}"))
            run("pdflatex", "-halt-on-error", "-interaction=nonstopmode", stock + ".tex")
            run("pdftex", "-ini", "-halt-on-error", "-interaction=nonstopmode",
                "-jobname=" + cached, "&pdflatex", "loader.ltx", cached + ".tex")
            run("pdflatex", "-halt-on-error", "-interaction=nonstopmode",
                "-fmt=" + cached, cached + ".tex")
            text = [run("pdftotext", "-layout", n + ".pdf", "-") for n in (stock, cached)]
            rasters = [run("pdftoppm", "-r", "120", n + ".pdf") for n in (stock, cached)]
            exact = text[0] == text[1] and rasters[0] == rasters[1]
            print(name, "text_exact", text[0] == text[1], "raster_exact",
                  rasters[0] == rasters[1], "expected_equivalence", expected_equal, flush=True)
            if exact != expected_equal:
                raise ValueError(f"Unexpected result for {name}")


if __name__ == "__main__":
    main()
