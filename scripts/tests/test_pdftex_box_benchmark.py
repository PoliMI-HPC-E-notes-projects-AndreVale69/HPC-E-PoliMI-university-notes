"""Regression tests for the controlled native-box workload generator."""
import gzip
import hashlib
import importlib.util
from pathlib import Path
import tempfile
import unittest

spec = importlib.util.spec_from_file_location(
    "box_benchmark", Path(__file__).resolve().parents[1] / "pdftex-box-benchmark.py")
box = importlib.util.module_from_spec(spec)
spec.loader.exec_module(box)


class BoxTests(unittest.TestCase):
    def test_control_sequences_are_unique_and_letter_only(self):
        names = [box.box_name(i) for i in range(128)]
        self.assertEqual(len(set(names)), 128)
        self.assertTrue(all(name.isascii() and name.isalpha() for name in names))
        self.assertEqual(names[0], "hpcBoxA")
        self.assertEqual(names[25], "hpcBoxZ")
        self.assertEqual(names[26], "hpcBoxAA")
        with self.assertRaises(ValueError):
            box.box_name(-1)

    def test_batched_edits_wrap_and_remain_unique(self):
        self.assertEqual(box.edit_indices(8, 3, 7), [7, 0, 1])
        self.assertCountEqual(box.edit_indices(8, 8, 3), range(8))
        for count in (0, 9):
            with self.assertRaises(ValueError):
                box.edit_indices(8, count, 0)

    def test_tikz_and_quantikz_revisions_change_output_source(self):
        self.assertIn("Box 1 v1", box.box_code(0, 1))
        self.assertIn(r"\gate{X}", box.box_code(1, 1))
        self.assertNotEqual(box.box_code(0, 0), box.box_code(0, 1))
        self.assertNotEqual(box.box_code(1, 0), box.box_code(1, 1))

    def test_full_source_allocates_and_replays_every_box(self):
        source = box.full_source([0, 1, 2])
        for i in range(3):
            name = box.box_name(i)
            self.assertIn(r"\newbox" + "\\" + name, source)
            self.assertIn(r"\copy" + "\\" + name, source)
        self.assertEqual(source.count(r"\csname endofdump\endcsname"), 1)

    def test_update_does_not_reallocate_or_rebuild_unchanged_boxes(self):
        source = box.update_source([0, 1, 0], [1])
        self.assertIn(box.box_name(1), source)
        self.assertNotIn(box.box_name(0), source)
        self.assertNotIn(box.box_name(2), source)
        self.assertNotIn(r"\newbox", source)
        self.assertTrue(source.endswith("\\dump\n"))

    def test_raw_hash_ignores_gzip_encoding(self):
        with tempfile.TemporaryDirectory() as tmp:
            p = Path(tmp) / "format.fmt"
            raw = b"format data" * 100
            for level in (0, 1, 9):
                p.write_bytes(gzip.compress(raw, compresslevel=level))
                self.assertEqual(box.raw_hash(p), hashlib.sha256(raw).hexdigest())


if __name__ == "__main__":
    unittest.main()
