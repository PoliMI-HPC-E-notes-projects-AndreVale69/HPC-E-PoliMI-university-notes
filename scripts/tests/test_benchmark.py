"""Tests for the benchmark's comparisons and conservative recommendations."""
import importlib.util
from pathlib import Path
import subprocess as sp
import tempfile
import unittest

spec = importlib.util.spec_from_file_location(
    "bench", Path(__file__).resolve().parents[1] / "latex-benchmark.py"
)
bench = importlib.util.module_from_spec(spec)
spec.loader.exec_module(bench)


def result(stock=(5, 5, 5), cached=(3, 3, 3)):
    return {
        "status": "complete",
        "comparisons": {key: {"different_pages": [], "text_exact": True,
                              "checkpoint_differences": []}
                        for key in ["cold", *(f"warm-{i}" for i in range(1, len(stock)+1))]},
        "runs": {
            "stock": [{"seconds": v} for v in (10, *stock)],
            "cached": [{"seconds": v, "format_used": True} for v in (14, *cached)],
        },
    }


class PolicyTests(unittest.TestCase):
    def test_gain(self):
        r = bench.recommend(result())
        self.assertEqual(r["policy"], "cached")
        self.assertEqual(r["warm_builds_to_break_even"], 2)

    def test_slow(self):
        self.assertEqual(bench.recommend(result(cached=(6, 6, 6)))["policy"], "stock")

    def test_small_gain(self):
        self.assertEqual(bench.recommend(result(cached=(4.8, 4.8, 4.8)))["policy"], "stock")

    def test_not_enough_samples(self):
        self.assertEqual(bench.recommend(result(stock=(5,), cached=(3,)))["policy"], "undetermined")

    def test_visual_mismatch(self):
        r = result()
        r["comparisons"]["cold"]["different_pages"] = [2]
        self.assertEqual(bench.recommend(r)["policy"], "stock")

    def test_text_mismatch(self):
        r = result()
        r["comparisons"]["cold"]["text_exact"] = False
        self.assertEqual(bench.recommend(r)["policy"], "stock")

    def test_checkpoint_mismatch(self):
        r = result()
        r["comparisons"]["cold"]["checkpoint_differences"] = ["main.aux"]
        self.assertEqual(bench.recommend(r)["policy"], "stock")

    def test_fallback(self):
        r = result()
        r["runs"]["cached"][1]["format_used"] = False
        self.assertEqual(bench.recommend(r)["policy"], "stock")

    def test_missing_comparison(self):
        r = result()
        del r["comparisons"]["warm-2"]
        self.assertEqual(bench.recommend(r)["policy"], "stock")

    def test_worker_sidecars_are_diagnostic(self):
        r = result()
        r["comparisons"]["cold"]["figure_worker_checkpoint_differences"] = ["tikz-cache/x.aux"]
        self.assertEqual(bench.recommend(r)["policy"], "cached")

    def test_incomplete(self):
        self.assertEqual(bench.recommend({"status": "incomplete"})["policy"], "stock")


class SnapshotTests(unittest.TestCase):
    def test_tracked_sources_only(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp) / "repo"
            root.mkdir()
            sp.run(["git", "init", "-q", str(root)], check=True)
            notes = root / "course" / "notes"
            notes.mkdir(parents=True)
            for name in ("main.tex", "main.pdf", "asset.pdf"):
                (notes / name).write_text(name)
            sp.run(["git", "-C", str(root), "add", "course"], check=True)
            (notes / "main.fmt").write_text("untracked cache")
            stage = Path(tmp) / "stage"
            stage.mkdir()
            key = bench.tracked_copy(root, Path("course/notes/main.tex"), stage)
            self.assertEqual(len(key), 64)
            self.assertEqual(sorted(p.name for p in stage.iterdir()), ["asset.pdf", "main.tex"])
            self.assertEqual((notes / "main.pdf").read_text(), "main.pdf")


if __name__ == "__main__":
    unittest.main()
