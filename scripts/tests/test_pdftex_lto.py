"""Fail-closed input checks for the isolated GCC LTO build recipe."""
from pathlib import Path
import subprocess as sp
import tempfile
import unittest

SCRIPT = Path(__file__).resolve().parents[1] / "pdftex-build-lto.sh"


class BuildInputTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)
        self.source = self.root / "source"
        web = self.source / "texk/web2c/pdftexdir/pdftex.web"
        web.parent.mkdir(parents=True)
        web.write_text("not the expected release")
        configure = self.source / "configure"
        configure.write_text("#!/bin/sh\nexit 99\n")
        configure.chmod(0o755)
        self.dest = self.root / "out"

    def run_script(self, *args):
        return sp.run(["bash", str(SCRIPT), *map(str, args)],
                      capture_output=True, text=True, timeout=5)

    def test_syntax(self):
        sp.run(["bash", "-n", str(SCRIPT)], check=True)

    def test_unknown_variant(self):
        result = self.run_script(self.source, self.dest, "unknown")
        self.assertEqual(result.returncode, 2)
        self.assertIn("Invalid engine variant", result.stderr)
        self.assertFalse(self.dest.exists())

    def test_in_source_destination(self):
        destination = self.source / "build"
        result = self.run_script(self.source, destination, "stock")
        self.assertEqual(result.returncode, 2)
        self.assertIn("outside the source tree", result.stderr)
        self.assertFalse(destination.exists())

    def test_existing_destination(self):
        self.dest.mkdir()
        (self.dest / "keep").write_text("unchanged")
        result = self.run_script(self.source, self.dest, "fastdump")
        self.assertEqual(result.returncode, 2)
        self.assertEqual((self.dest / "keep").read_text(), "unchanged")

    def test_unrecognized_source_release(self):
        # The host may not have a complete GCC toolchain. A missing tool
        # must also fail without creating or changing the output tree.
        result = self.run_script(self.source, self.dest, "stock")
        self.assertEqual(result.returncode, 2)
        self.assertTrue("Unsupported pdfTeX WEB source" in result.stderr or
                        "Missing command" in result.stderr)
        self.assertFalse(self.dest.exists())


if __name__ == "__main__":
    unittest.main()
