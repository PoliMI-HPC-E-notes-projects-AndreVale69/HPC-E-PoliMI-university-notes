"""Tests for lossless gzip re-encoding and replay input isolation."""
import gzip
import importlib.util
from pathlib import Path
import tempfile
import unittest

spec = importlib.util.spec_from_file_location(
    "codec", Path(__file__).resolve().parents[1] / "pdftex-format-codec.py")
codec = importlib.util.module_from_spec(spec)
spec.loader.exec_module(codec)


class EncodingTests(unittest.TestCase):
    def test_lossless_deterministic_encodings(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            raw = b"format data\0" * 10000
            source = root / "source.fmt"
            source.write_bytes(gzip.compress(raw, compresslevel=1, mtime=0))
            expected = codec.digest(source, compressed=True)
            sizes = {}
            for level in (0, 1, 3, 6, 9):
                first, second = root / f"{level}.fmt", root / f"{level}-again.fmt"
                codec.encode(source, first, level)
                codec.encode(source, second, level)
                self.assertEqual(gzip.decompress(first.read_bytes()), raw)
                self.assertEqual(codec.digest(first, compressed=True), expected)
                self.assertEqual(codec.digest(first), codec.digest(second))
                sizes[level] = first.stat().st_size
            self.assertGreater(sizes[0], sizes[1])

    def test_existing_destination_rejected(self):
        with tempfile.TemporaryDirectory() as tmp:
            source = Path(tmp) / "source.fmt"
            source.write_bytes(gzip.compress(b"test"))
            with self.assertRaises(FileExistsError):
                codec.encode(source, source, 0)
            self.assertEqual(gzip.decompress(source.read_bytes()), b"test")

    def test_invalid_gzip_rejected(self):
        with tempfile.TemporaryDirectory() as tmp:
            source = Path(tmp) / "bad.fmt"
            source.write_bytes(b"not gzip")
            with self.assertRaises(gzip.BadGzipFile):
                codec.encode(source, Path(tmp) / "out.fmt", 0)

    def test_order_is_deterministic_and_complete(self):
        items = ["original", "gzip-0", "gzip-1", "gzip-3", "gzip-6"]
        self.assertEqual(codec.order(items, 0), items)
        for i in range(10):
            self.assertCountEqual(codec.order(items, i), items)
        self.assertNotEqual(codec.order(items, 1), items)


class SnapshotTests(unittest.TestCase):
    def test_source_change_changes_digest(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            file = root / "main.tex"
            file.write_text("before")
            digest = codec.snapshot_digest(root)
            file.write_text("after")
            self.assertNotEqual(codec.snapshot_digest(root), digest)

    def test_symlink_rejected(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root / "file").write_text("source")
            (root / "link").symlink_to(root / "file")
            with self.assertRaisesRegex(ValueError, "Unsupported symlink"):
                codec.snapshot_digest(root)


if __name__ == "__main__":
    unittest.main()
