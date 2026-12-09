"""Regression tests for isolated full-document TikZ workers."""
import importlib.util
from pathlib import Path
import shutil
import subprocess as sp
import tempfile
import unittest
from unittest.mock import patch

spec = importlib.util.spec_from_file_location(
    "workers", Path(__file__).resolve().parents[1] / "pdftex-isolated-workers.py")
workers = importlib.util.module_from_spec(spec)
spec.loader.exec_module(workers)

TARGET = "tikz-cache/figure"
RECIPE = ('\tpdflatex -shell-escape -halt-on-error -interaction=batchmode '
          '-jobname "tikz-cache/figure" '
          '"\\def\\tikzexternalrealjob{main}\\input{main}"')


class RewriteTests(unittest.TestCase):
    def test_exact_recipe_rewritten(self):
        makefile = TARGET + ".pdf:\n" + RECIPE + "\n"
        actual = workers.rewrite(makefile, "main", [TARGET], Path("/tools/helper.py"))
        self.assertIn("\tpython3 /tools/helper.py run " + TARGET, actual)
        self.assertNotIn("pdflatex", actual)
        self.assertTrue(actual.startswith(TARGET + ".pdf:"))

    def test_duplicate_recipe_rejected(self):
        with self.assertRaisesRegex(ValueError, "duplicate"):
            workers.rewrite(RECIPE + "\n" + RECIPE, "main", [TARGET], Path("/helper"))

    def test_unexpected_and_missing_recipes_rejected(self):
        for recipe in ("", RECIPE.replace("-shell-escape ", ""), RECIPE.replace("{main}", "{other}")):
            with self.subTest(recipe=recipe), self.assertRaises(ValueError):
                workers.rewrite(recipe, "main", [TARGET], Path("/helper"))


class IsolationTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.stage = Path(self.temp.name).resolve() / "stage"
        self.stage.mkdir()
        (self.stage / "tikz-cache").mkdir()
        (self.stage / "main.figlist").write_text(TARGET + "\n")
        (self.stage / "main.makefile").write_text(TARGET + ".pdf:\n" + RECIPE + "\n")
        (self.stage / "main.out").write_text("original bookmark")
        (self.stage / (TARGET + ".md5")).write_text("discovery digest")

    def test_nonempty_dependencies_rejected(self):
        (self.stage / (TARGET + ".dep")).write_text("other.pdf")
        with self.assertRaisesRegex(ValueError, "dependencies"):
            workers.prepare(self.stage, "main")
        self.assertFalse((self.stage / workers.CONTEXT).exists())

    def test_symlink_rejected(self):
        (self.stage / "link.tex").symlink_to(self.stage / "main.out")
        with self.assertRaisesRegex(ValueError, "Symlinked"):
            workers.prepare(self.stage, "main")

    def test_duplicate_targets_rejected(self):
        (self.stage / "main.figlist").write_text((TARGET + "\n") * 2)
        with self.assertRaisesRegex(ValueError, "duplicate"):
            workers.prepare(self.stage, "main")

    @unittest.skipUnless(shutil.which("rsync"), "requires rsync")
    def test_private_writes_and_target_publication(self):
        workers.prepare(self.stage, "main")
        ctx = self.stage / workers.CONTEXT
        original_run = sp.run

        def fake(cmd, **kwargs):
            if cmd[0] != "pdflatex":
                return original_run(cmd, **kwargs)
            work = kwargs["cwd"]
            self.assertEqual((work / "main.out").read_text(), "original bookmark")
            (work / "main.out").write_text("private bookmark")
            (work / (TARGET + ".md5")).write_text("private digest")
            (work / (TARGET + ".pdf")).write_bytes(b"new figure")
            (work / (TARGET + ".dpth")).write_bytes(b"depth")
            return sp.CompletedProcess(cmd, 0)

        with patch.object(workers.sp, "run", side_effect=fake):
            workers.run(self.stage, TARGET)
        self.assertEqual((self.stage / "main.out").read_text(), "original bookmark")
        self.assertEqual((ctx / "snapshot/main.out").read_text(), "original bookmark")
        self.assertEqual((self.stage / (TARGET + ".md5")).read_text(), "discovery digest")
        self.assertEqual((self.stage / (TARGET + ".pdf")).read_bytes(), b"new figure")
        self.assertEqual((self.stage / (TARGET + ".dpth")).read_bytes(), b"depth")

    @unittest.skipUnless(shutil.which("rsync"), "requires rsync")
    def test_new_dependencies_prevent_publication(self):
        workers.prepare(self.stage, "main")
        original_run = sp.run

        def fake(cmd, **kwargs):
            if cmd[0] != "pdflatex":
                return original_run(cmd, **kwargs)
            work = kwargs["cwd"]
            (work / (TARGET + ".pdf")).write_bytes(b"new")
            (work / (TARGET + ".dep")).write_text("another.pdf")
            return sp.CompletedProcess(cmd, 0)

        with patch.object(workers.sp, "run", side_effect=fake):
            with self.assertRaisesRegex(RuntimeError, "unsupported dependencies"):
                workers.run(self.stage, TARGET)
        self.assertFalse((self.stage / (TARGET + ".pdf")).exists())

    @unittest.skipUnless(shutil.which("rsync"), "requires rsync")
    def test_stale_snapshot_pdf_cannot_mask_failure(self):
        (self.stage / (TARGET + ".pdf")).write_bytes(b"stale")
        workers.prepare(self.stage, "main")
        original_run = sp.run

        def fake(cmd, **kwargs):
            if cmd[0] != "pdflatex":
                return original_run(cmd, **kwargs)
            self.assertFalse((kwargs["cwd"] / (TARGET + ".pdf")).exists())
            return sp.CompletedProcess(cmd, 0)

        with patch.object(workers.sp, "run", side_effect=fake):
            with self.assertRaisesRegex(RuntimeError, "Worker failed"):
                workers.run(self.stage, TARGET)
        self.assertEqual((self.stage / (TARGET + ".pdf")).read_bytes(), b"stale")


if __name__ == "__main__":
    unittest.main()
