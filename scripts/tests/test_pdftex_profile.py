"""Regression tests for the standalone perf profiling harness."""
import importlib.util
from pathlib import Path
import tempfile
import unittest

spec = importlib.util.spec_from_file_location(
    "pdftex_profile", Path(__file__).resolve().parents[1] / "pdftex-profile.py")
profile = importlib.util.module_from_spec(spec)
spec.loader.exec_module(profile)

EVENTS = ("cycles:u", "instructions:u")
GOOD = "200;;cycles:u;1000;100.00;;\n300;;instructions:u;1000;99.99;;\n"


class CounterTests(unittest.TestCase):
    def test_exact_counts_and_ratio(self):
        counts = profile.parse_stat(GOOD, EVENTS)
        self.assertEqual(counts["cycles:u"], {"count": 200, "running_percent": 100.0})
        self.assertEqual(profile.ratio(counts, "instructions:u", "cycles:u"), 1.5)

    def test_missing_event_fails(self):
        with self.assertRaisesRegex(ValueError, "Missing perf events"):
            profile.parse_stat(GOOD.splitlines()[0], EVENTS)

    def test_unavailable_event_fails(self):
        with self.assertRaisesRegex(ValueError, "Unavailable perf event"):
            profile.parse_stat(GOOD.replace("200;", "<not supported>;"), EVENTS)

    def test_duplicate_event_fails(self):
        with self.assertRaisesRegex(ValueError, "Duplicate"):
            profile.parse_stat(GOOD + GOOD, EVENTS)

    def test_multiplexed_event_fails(self):
        for fraction in ("66.0", "nan", "101.0"):
            with self.subTest(fraction=fraction):
                with self.assertRaisesRegex(ValueError, "Insufficient running"):
                    profile.parse_stat(GOOD.replace("100.00", fraction), EVENTS)

    def test_zero_denominator_is_not_a_ratio(self):
        counts = profile.parse_stat(GOOD.replace("200;", "0;"), EVENTS)
        self.assertIsNone(profile.ratio(counts, "instructions:u", "cycles:u"))


class SnapshotTests(unittest.TestCase):
    def test_snapshot_content_and_paths(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root / "main.tex").write_text("one")
            original = profile.snapshot_digest(root)
            (root / "main.tex").write_text("two")
            self.assertNotEqual(original, profile.snapshot_digest(root))
            (root / "main.tex").write_text("one")
            self.assertEqual(original, profile.snapshot_digest(root))
            (root / "main.tex").rename(root / "other.tex")
            self.assertNotEqual(original, profile.snapshot_digest(root))

    def test_symlink_rejected(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root / "other").write_text("source")
            (root / "link").symlink_to(root / "other")
            with self.assertRaisesRegex(ValueError, "Unsupported symlink"):
                profile.snapshot_digest(root)


if __name__ == "__main__":
    unittest.main()
