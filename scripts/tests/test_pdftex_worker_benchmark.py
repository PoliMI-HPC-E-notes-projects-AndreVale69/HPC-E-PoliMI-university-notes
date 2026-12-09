"""Regression tests for renderer classification in the worker experiment."""
import importlib.util
from pathlib import Path
import unittest

spec = importlib.util.spec_from_file_location(
    "worker_benchmark", Path(__file__).resolve().parents[1] / "pdftex-worker-benchmark.py")
bench = importlib.util.module_from_spec(spec)
spec.loader.exec_module(bench)


class BenchmarkTests(unittest.TestCase):
    def test_explicit_worker_flags(self):
        self.assertEqual(bench.build_flags("stock", 6), ("stock", {}))
        self.assertEqual(bench.build_flags("staged", 6),
                         ("cached", {"LATEX_JOBS": "6", "LATEX_ISOLATED_WORKERS": "off"}))
        self.assertEqual(bench.build_flags("isolated", 3),
                         ("cached", {"LATEX_JOBS": "3", "LATEX_ISOLATED_WORKERS": "on"}))
        with self.assertRaises(ValueError):
            bench.build_flags("unknown", 1)

    def test_classify_success_and_fallback(self):
        result = bench.classify("TikZ: isolated full-document workers completed\n"
                                "TikZ: staged figures published")
        self.assertEqual(result, {"isolated_completed": True, "serial_recovery": False, "staged": True})
        for marker in ("retrying remaining targets sequentially", "serial retry",
                       "using serial generation"):
            with self.subTest(marker=marker):
                self.assertTrue(bench.classify(marker)["serial_recovery"])
                self.assertFalse(bench.classify(marker)["isolated_completed"])

    def test_equivalence_requires_main_output(self):
        check = {"different_pages": [], "text_exact": True, "checkpoint_differences": [],
                 "figure_worker_checkpoint_differences": ["private.aux"]}
        self.assertTrue(bench.equivalent(check))
        for key, value in (("different_pages", [1]), ("text_exact", False),
                           ("checkpoint_differences", ["main.aux"])):
            self.assertFalse(bench.equivalent({**check, key: value}))
        self.assertFalse(bench.equivalent({}))


if __name__ == "__main__":
    unittest.main()
