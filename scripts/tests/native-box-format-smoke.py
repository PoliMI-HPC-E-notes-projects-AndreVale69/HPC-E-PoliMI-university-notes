#!/usr/bin/env python3
"""Experimental portable native-box dump/redump regression; no course files edited."""
import argparse
import gzip
import hashlib
import os
from pathlib import Path
import shutil
import subprocess as sp
import sys
import tempfile

SCRIPTS = Path(__file__).resolve().parents[1]
HOOK = b"   \\dump\n}% \\endofdump"
UPDATE_JOB = "hpc-native-box-update"
STARTUP = rb"""
   \newtoks\HPCOriginalStartup
   \HPCOriginalStartup=\expandafter{\the\everyjob}
   \def\HPCStartJob{\ifnum\pdfstrcmp{\jobname}{hpc-native-box-update}=0\relax
     \let\HPCDoStartup\relax
     \else\def\HPCDoStartup{\the\HPCOriginalStartup}\fi
     \HPCDoStartup}
   \everyjob{\HPCStartJob}
"""
PREAMBLE = r"""\documentclass{article}
\usepackage{tikz}
\usepackage{quantikz}
\pagestyle{empty}
"""
TIKZ = r"\begin{tikzpicture}\draw[blue,thick] (0,0) rectangle (2,1);\node at (1,.5) {Test};\end{tikzpicture}"
CIRCUIT = r"\begin{quantikz}\lstick{$\ket{0}$}&\gate{H}&\qw\end{quantikz}"
NAMES = ("hpcBoxA", "hpcBoxB")


def body(boxes):
    return "\\begin{document}\n" + "".join(
        "Before " + box + " after.\\par\n" for box in boxes
    ) + "\\end{document}\n"


def definition(name, code, allocate=False):
    return (("\\newbox\\" + name + "\n") if allocate else "") + (
        "\\global\\setbox\\" + name + "=\\hbox{" + code + "}\n"
    )


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--fastdump", type=Path, help="Optional compatible patched pdfTeX")
    args = parser.parse_args()
    env = dict(os.environ, SOURCE_DATE_EPOCH="1780000000", FORCE_SOURCE_DATE="1")
    with tempfile.TemporaryDirectory(prefix="latex-native-box-") as work:
        root = Path(work)

        def run(*cmd):
            result = sp.run(cmd, cwd=root, env=env, stdout=sp.PIPE, stderr=sp.STDOUT)
            if result.returncode:
                raise RuntimeError(f"{cmd}: {result.stdout.decode(errors='replace')[-3000:]}")
            return result.stdout

        def write(name, data):
            (root / name).write_text(data, encoding="utf-8")

        def compile_tex(name, fmt=None, source=None):
            cmd = ["pdflatex", "-halt-on-error", "-interaction=nonstopmode", "-jobname=" + name]
            if fmt:
                cmd.append("-fmt=" + fmt)
            run(*cmd, source or name + ".tex")

        def compare(a, b):
            for name in (a, b):
                run("pdftotext", name + ".pdf", name + ".txt")
                run("pdftoppm", "-r", "120", name + ".pdf", name)
            assert (root / (a + ".txt")).read_bytes() == (root / (b + ".txt")).read_bytes(), "text differs"
            ap, bp = sorted(root.glob(a + "-*.ppm")), sorted(root.glob(b + "-*.ppm"))
            assert ap and len(ap) == len(bp), "page count differs"
            for p, q in zip(ap, bp):
                assert p.read_bytes() == q.read_bytes(), "raster differs"

        installed = run("kpsewhich", "mylatexformat.ltx").decode().strip()
        run(sys.executable, str(SCRIPTS / "latex-preamble.py"), "adapter", installed, "loader.ltx")
        loader = root / "loader.ltx"
        data = loader.read_bytes()
        if data.count(HOOK) != 1:
            raise ValueError("Unrecognized format dump hook")
        loader.write_bytes(data.replace(HOOK, STARTUP + HOOK, 1))

        initial = (TIKZ, CIRCUIT)
        write("stock.tex", PREAMBLE + body(initial))
        write("cached.tex", PREAMBLE + "".join(definition(n, c, True) for n, c in zip(NAMES, initial))
              + "\\csname endofdump\\endcsname\n" + body([r"\leavevmode\copy" + "\\" + n + "{}" for n in NAMES]))
        compile_tex("stock")
        run("pdftex", "-ini", "-halt-on-error", "-interaction=nonstopmode",
            "-jobname=cached", "&pdflatex", "loader.ltx", "cached.tex")
        compile_tex("cached", "cached")
        compare("stock", "cached")
        print("PASS initial TikZ + Quantikz box replay", flush=True)

        updated = (TIKZ, CIRCUIT.replace(r"\gate{H}", r"\gate{X}"))
        write("edited.tex", PREAMBLE + body(updated))
        write("update.tex", definition(NAMES[1], updated[1]) + "\\dump\n")
        compile_tex("edited")
        base_args = ["-ini", "-halt-on-error", "-interaction=nonstopmode",
                     "-jobname=" + UPDATE_JOB, "&cached", "update.tex"]
        run("pdftex", *base_args)
        generated = root / (UPDATE_JOB + ".fmt")
        stock_hash = hashlib.sha256(gzip.decompress(generated.read_bytes())).hexdigest()
        shutil.move(generated, root / "stock-update.fmt")
        compile_tex("replayed", "stock-update", "cached.tex")
        compare("edited", "replayed")
        print("PASS incremental Quantikz update with stock INITEX", flush=True)

        if args.fastdump:
            run(sys.executable, str(SCRIPTS / "latex-fastdump.py"), "run",
                str(args.fastdump.resolve()), *base_args)
            fast_hash = hashlib.sha256(gzip.decompress(generated.read_bytes())).hexdigest()
            assert stock_hash == fast_hash, "format bytes differ"
            shutil.move(generated, root / "fast-update.fmt")
            compile_tex("fastreplay", "fast-update", "cached.tex")
            compare("edited", "fastreplay")
            print("PASS FastDump format bytes and edited raster/text", flush=True)

        # Chain another update: modify the ordinary TikZ box while retaining
        # the edited circuit from the previous format.
        final = (TIKZ.replace("{Test}", "{Next}"), updated[1])
        write("final.tex", PREAMBLE + body(final))
        write("update.tex", definition(NAMES[0], final[0]) + "\\dump\n")
        compile_tex("final")
        args2 = [*base_args[:-2], "&stock-update", "update.tex"]
        run("pdftex", *args2)
        final_hash = hashlib.sha256(gzip.decompress(generated.read_bytes())).hexdigest()
        shutil.move(generated, root / "final-update.fmt")
        compile_tex("finalreplay", "final-update", "cached.tex")
        compare("final", "finalreplay")
        print("PASS chained TikZ update preserving the edited circuit", flush=True)
        if args.fastdump:
            run(sys.executable, str(SCRIPTS / "latex-fastdump.py"), "run",
                str(args.fastdump.resolve()), *args2)
            assert final_hash == hashlib.sha256(gzip.decompress(generated.read_bytes())).hexdigest(), "chained format bytes differ"
            shutil.move(generated, root / "final-fast.fmt")
            compile_tex("finalfast", "final-fast", "cached.tex")
            compare("final", "finalfast")
            print("PASS chained FastDump update", flush=True)


if __name__ == "__main__":
    main()
