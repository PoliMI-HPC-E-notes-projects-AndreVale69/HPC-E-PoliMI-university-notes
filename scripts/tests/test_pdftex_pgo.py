"""Tests for fail-closed PGO workload manifests and build recipe syntax."""
import importlib.util
import json
from pathlib import Path
import subprocess as sp
import tempfile
import unittest

SCRIPTS = Path(__file__).resolve().parents[1]
spec = importlib.util.spec_from_file_location("train", SCRIPTS / "pdftex-pgo-train.py")
train = importlib.util.module_from_spec(spec)
spec.loader.exec_module(train)


class TrainingTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)
        self.seed = self.root / "seed"
        self.seed.mkdir()
        self.manifest = self.root / "training.json"
        self.row = {"name": "math", "seed": str(self.seed),
                    "args": ["-fmt=pdflatex", "main.tex"], "repeat": 2}

    def load(self, rows):
        self.manifest.write_text(json.dumps({"workloads": rows}))
        return train.load_manifest(self.manifest)

    def test_valid_manifest(self):
        self.assertEqual(self.load([self.row]), [self.row])

    def test_reject_empty_and_duplicate_workloads(self):
        for rows in ([], [self.row, self.row]):
            with self.subTest(rows=rows), self.assertRaises(ValueError):
                self.load(rows)

    def test_reject_invalid_names(self):
        for name in ("", "../escape", "/absolute", "white space"):
            with self.subTest(name=name), self.assertRaises(ValueError):
                self.load([{**self.row, "name": name}])

    def test_reject_invalid_seeds(self):
        for seed in ("relative", str(self.root / "missing")):
            with self.subTest(seed=seed), self.assertRaises(ValueError):
                self.load([{**self.row, "seed": seed}])

    def test_reject_invalid_arguments(self):
        for args in ([], "main.tex", [1], [""], ["a\0b"]):
            with self.subTest(args=args), self.assertRaises(ValueError):
                self.load([{**self.row, "args": args}])

    def test_reject_invalid_repetitions(self):
        for repeat in (0, -1, 101, True, 1.5, "2"):
            with self.subTest(repeat=repeat), self.assertRaises(ValueError):
                self.load([{**self.row, "repeat": repeat}])

    def test_reject_unknown_fields(self):
        with self.assertRaises(ValueError):
            self.load([{**self.row, "extra": "value"}])

    def test_shell_syntax(self):
        sp.run(["bash", "-n", str(SCRIPTS / "pdftex-build-pgo.sh")], check=True)

    def test_existing_build_destination_rejected(self):
        self.load([self.row])
        result = sp.run(["bash", str(SCRIPTS / "pdftex-build-pgo.sh"),
                         str(self.seed), str(self.root), str(self.manifest)],
                        capture_output=True, text=True, timeout=5)
        self.assertEqual(result.returncode, 2)
        self.assertIn("new output directory", result.stderr)
        self.assertTrue(self.manifest.exists())


if __name__ == "__main__":
    unittest.main()
