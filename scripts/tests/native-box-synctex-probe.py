#!/usr/bin/env python3
"""Check whether native box replay preserves navigation for a shared figure file.

Exit 1 for a navigation mismatch, even if raster and text are identical.
This is a research eligibility probe, not a passing correctness fixture.
"""
import argparse
import importlib.util
import json
import os
from pathlib import Path
import subprocess as sp
import sys
import tempfile

SCRIPTS = Path(__file__).resolve().parents[1]


def load(name, path):
    spec = importlib.util.spec_from_file_location(name, path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


fixture = load("fixture", SCRIPTS / "tests/native-box-format-smoke.py")
sync = load("sync", SCRIPTS / "synctex-check.py")
DEFAULT_CIRCUIT = r"""\begin{quantikz}
    \lstick{$\ket{0}$} & \gate{H} & \gate{CNOT} &
\end{quantikz}"""


def exercise(root, circuit):
    env = dict(os.environ, SOURCE_DATE_EPOCH="1780000000", FORCE_SOURCE_DATE="1", LC_ALL="C")

    def run(directory, *cmd):
        result = sp.run(cmd, cwd=directory, env=env, stdout=sp.PIPE,
                        stderr=sp.PIPE, timeout=120)
        if result.returncode:
            raise RuntimeError(f"{cmd}: {result.stdout[-3000:]!r} {result.stderr[-3000:]!r}")
        return result.stdout

    for mode in ("stock", "cached"):
        directory = root / mode
        directory.mkdir()
        (directory / "circuit.tex").write_text(circuit + "%\n")
        preamble = fixture.PREAMBLE
        content = r"\input{circuit.tex}"
        if mode == "cached":
            preamble += fixture.definition("hpcBox", content, True)
            preamble += "\\csname endofdump\\endcsname\n"
            content = r"\leavevmode\copy\hpcBox{}"
        (directory / "main.tex").write_text(preamble + fixture.body([content]))
        common = ("-synctex=-1", "-halt-on-error", "-interaction=nonstopmode", "-no-shell-escape")
        if mode == "cached":
            installed = run(directory, "kpsewhich", "mylatexformat.ltx").decode().strip()
            run(directory, sys.executable, str(SCRIPTS / "latex-preamble.py"), "adapter",
                installed, "loader.ltx")
            run(directory, "pdftex", "-ini", *common, "-jobname=main",
                "&pdflatex", "loader.ltx", "main.tex")
        run(directory, "pdflatex", *common, *(["-fmt=main"] if mode == "cached" else []), "main.tex")
    stock, cached = root / "stock", root / "cached"
    text_exact = run(stock, "pdftotext", "-layout", "main.pdf", "-") == run(
        cached, "pdftotext", "-layout", "main.pdf", "-")
    raster_exact = run(stock, "pdftoppm", "-r", "120", "main.pdf") == run(
        cached, "pdftoppm", "-r", "120", "main.pdf")
    if not text_exact or not raster_exact:
        raise ValueError("Visual equivalence failed; navigation comparison is not meaningful")
    queries = []
    coordinates = set()
    for line in sync.source_lines(stock / "circuit.tex", False):
        request = ["view", "-i", f"{line}:1:circuit.tex", "-o", "main.pdf"]
        a, b = [sync.query(d, request, sync.FORWARD) for d in (stock, cached)]
        coordinates.update((v[0], v[1], v[2]) for v in a)
        queries.append({"line": line, "stock_results": len(a), "cached_results": len(b),
                        "exact": a == b})
    if not coordinates:
        raise ValueError("No reference navigation coordinates")
    reverse = []
    for page, x, y in sorted(coordinates):
        request = ["edit", "-o", f"{page}:{x}:{y}:main.pdf"]
        a, b = [sync.query(d, request, sync.REVERSE) for d in (stock, cached)]
        reverse.append({"page": page, "x": x, "y": y, "stock": a, "cached": b, "exact": a == b})
    result = {"version": 1, "text_exact": text_exact, "raster_exact": raster_exact,
              "dpi": 120, "forward": queries, "reverse": reverse,
              "navigation_exact": all(r["exact"] for r in queries + reverse)}
    (root / "report.json").write_text(json.dumps(result, indent=2) + "\n")
    print("Forward exact:", sum(r["exact"] for r in queries), "/", len(queries))
    print("Reverse exact:", sum(r["exact"] for r in reverse), "/", len(reverse))
    print("Navigation exact:", result["navigation_exact"])
    return int(not result["navigation_exact"])


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--circuit", type=Path, help="Trusted standalone figure snippet")
    parser.add_argument("--output", type=Path, help="New diagnostic directory")
    args = parser.parse_args()
    circuit = args.circuit.read_text().rstrip("\n") if args.circuit else DEFAULT_CIRCUIT
    if args.output:
        root = args.output.resolve()
        if root.exists() or root.is_relative_to(SCRIPTS.parent):
            parser.error("Use a new diagnostic directory outside the repository")
        root.mkdir(parents=True)
        return exercise(root, circuit)
    with tempfile.TemporaryDirectory(prefix="native-box-synctex-") as tmp:
        return exercise(Path(tmp), circuit)


if __name__ == "__main__":
    sys.exit(main())
