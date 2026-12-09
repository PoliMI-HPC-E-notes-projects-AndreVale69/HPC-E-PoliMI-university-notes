"""Regression tests for the standalone SyncTeX parity validator."""
import gzip
import importlib.util
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

spec = importlib.util.spec_from_file_location(
    "synctex_check", Path(__file__).resolve().parents[1] / "synctex-check.py")
sync = importlib.util.module_from_spec(spec)
spec.loader.exec_module(sync)

FORWARD = ("1", "10", "20", "3", "4", "5", "6")


class ParsingTests(unittest.TestCase):
    def test_sample(self):
        self.assertEqual(sync.sample(list(range(10)), 3), [0, 4, 9])
        self.assertEqual(sync.sample(list(range(10)), 1), [5])
        self.assertEqual(sync.sample([1, 2], 0), [1, 2])

    def test_results_normalize_only_build_paths(self):
        with tempfile.TemporaryDirectory() as tmp:
            directory = Path(tmp).resolve()
            output = (f"SyncTeX result begin\nOutput:main.pdf\nInput:{directory}/./sections/a.tex\n"
                      "Line:7\nColumn:-1\nSyncTeX result end\n")
            self.assertEqual(sync.parse_results(output, sync.REVERSE, directory),
                             [("sections/a.tex", "7", "-1")])
            self.assertEqual(sync.relative_input("/external/a.tex", directory), "/external/a.tex")

    def test_missing_and_malformed_results(self):
        directory = Path("/tmp")
        self.assertEqual(sync.parse_results("SyncTeX Warning: No tag for foo", sync.FORWARD, directory), [])
        with self.assertRaises(ValueError):
            sync.parse_results("SyncTeX result begin\nOutput:main.pdf\n", sync.FORWARD, directory)
        with self.assertRaises(ValueError):
            sync.parse_results("SyncTeX result begin\nOutput:main.pdf\nPage:1\nSyncTeX result end", sync.FORWARD, directory)

    def test_compressed_input_tags(self):
        with tempfile.TemporaryDirectory() as tmp:
            directory = Path(tmp).resolve()
            with gzip.open(directory / "main.synctex.gz", "wt") as stream:
                stream.write(f"Input:1:{directory}/./main.tex\nInput:2:/external/other.tex\n"
                             "Content:\n{1\nInput:3:./sections/a.tex\n}1\n")
            self.assertEqual(sync.input_tags(directory, "main"),
                             {"main.tex": f"{directory}/./main.tex", "sections/a.tex": "./sections/a.tex"})


class PairTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.pair = Path(self.tmp.name).resolve()
        for mode in ("stock", "cached"):
            directory = self.pair / mode
            directory.mkdir()
            (directory / "main.tex").write_text(
                "\\documentclass{article}\n\\begin{document}\n% comment\nHello\n\\end{document}\n")
            (directory / "main.pdf").touch()
            (directory / "main.synctex").write_text("Input:1:./main.tex\nContent:\n")

    def test_exact_both_directions(self):
        with patch.object(sync, "query", side_effect=lambda d, a, f:
                          [FORWARD] if f == sync.FORWARD else [("main.tex", "4", "-1")]):
            r = sync.compare_pair(self.pair, "main.tex")
        self.assertTrue(r["passed"])
        self.assertEqual(r["forward"], {"queries": 1, "exact": 1})
        self.assertEqual(r["reverse"], {"queries": 1, "exact": 1})
        self.assertEqual(r["coverage"][0]["eligible_lines"], 1)

    def test_forward_mismatch_and_union_reverse_points(self):
        def fake(directory, args, fields):
            if fields == sync.REVERSE:
                return [("main.tex", "4", "-1")]
            return [FORWARD] if directory.name == "stock" else [("2", *FORWARD[1:])]
        with patch.object(sync, "query", side_effect=fake):
            r = sync.compare_pair(self.pair, "main.tex")
        self.assertFalse(r["passed"])
        self.assertEqual(r["forward"]["mismatch"], 1)
        self.assertEqual(r["reverse"]["exact"], 2)

    def test_reverse_mismatch(self):
        def fake(directory, args, fields):
            if fields == sync.FORWARD:
                return [FORWARD]
            return [("main.tex", "4" if directory.name == "stock" else "5", "-1")]
        with patch.object(sync, "query", side_effect=fake):
            r = sync.compare_pair(self.pair, "main.tex")
        self.assertFalse(r["passed"])
        self.assertEqual(r["reverse"]["mismatch"], 1)

    def test_no_mapping_is_not_success(self):
        with patch.object(sync, "query", return_value=[]):
            r = sync.compare_pair(self.pair, "main.tex")
        self.assertFalse(r["passed"])
        self.assertEqual(r["forward"]["both_empty"], 1)

    def test_missing_cached_tag(self):
        (self.pair / "cached/main.synctex").write_text("Content:\n")
        with patch.object(sync, "query", side_effect=lambda d, a, f:
                          [FORWARD] if f == sync.FORWARD else [("main.tex", "4", "-1")]):
            r = sync.compare_pair(self.pair, "main.tex")
        self.assertFalse(r["passed"])
        self.assertEqual(r["forward"]["mismatch"], 1)

    def test_different_sources_rejected(self):
        (self.pair / "cached/main.tex").write_text("Changed")
        with self.assertRaisesRegex(ValueError, "Different source"):
            sync.compare_pair(self.pair, "main.tex")

    def test_generated_unpaired_source_is_reported(self):
        stock = self.pair / "stock"
        (stock / "generated.tex").touch()
        (stock / "main.synctex").write_text("Input:1:./main.tex\nInput:2:./generated.tex\nContent:\n")
        with patch.object(sync, "query", side_effect=lambda d, a, f:
                          [FORWARD] if f == sync.FORWARD else [("main.tex", "4", "-1")]):
            r = sync.compare_pair(self.pair, "main.tex")
        self.assertEqual(r["excluded_unpaired_inputs"], ["generated.tex"])


if __name__ == "__main__":
    unittest.main()
