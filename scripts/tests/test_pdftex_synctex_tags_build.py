"""Checks that the experimental relink redirects all compiler outputs."""
import importlib.util
from pathlib import Path
import unittest

spec = importlib.util.spec_from_file_location(
    "build", Path(__file__).resolve().parents[1] / "pdftex-build-synctex-tags.py")
build = importlib.util.module_from_spec(spec)
spec.loader.exec_module(build)

LOG = """gcc -O2 -I. -MT synctexdir/pdftex-synctex.o -MD -MP -MF ignored -c -o synctexdir/pdftex-synctex.o original.c
libtool: link: g++ -O2 -o pdftex core.o synctexdir/pdftex-synctex.o lib.a
"""


class BuildTests(unittest.TestCase):
    def test_redirected_outputs(self):
        out = Path("/tmp/variant")
        cc, ld = build.commands(LOG, out, out / "synctex.c")
        self.assertEqual(cc, ["gcc", "-O2", "-I.", "-c", "-o",
                             str(out / "synctex.o"), str(out / "synctex.c")])
        self.assertEqual(ld, ["g++", "-O2", "-o", str(out / "pdftex"),
                             "core.o", str(out / "synctex.o"), "lib.a"])

    def test_incomplete_or_unrecognized_log_rejected(self):
        for log in ("", LOG.replace("gcc", "clang"), LOG.replace("g++", "clang++"),
                    LOG.replace("-MT synctexdir/pdftex-synctex.o", "-MT wrong.o"),
                    LOG.replace("core.o", "synctexdir/pdftex-synctex.o")):
            with self.subTest(log=log), self.assertRaises(ValueError):
                build.commands(log, Path("/tmp/out"), Path("/tmp/out/source.c"))


if __name__ == "__main__":
    unittest.main()
