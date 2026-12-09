"""Transactional cache publication, corruption and concurrent writer regression tests."""
import gzip
import importlib.util
import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch
from concurrent.futures import ThreadPoolExecutor
from threading import Barrier

spec = importlib.util.spec_from_file_location(
    "box_store", Path(__file__).resolve().parents[1] / "pdftex-box-store.py")
store = importlib.util.module_from_spec(spec)
spec.loader.exec_module(store)


class StoreTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name).resolve()
        self.work = self.root / "work"
        self.work.mkdir()
        self.engine = self.root / "engine"
        self.engine.write_bytes(b"fixture engine")
        self.external = self.root / "package.sty"
        self.external.write_text("package")
        for name in ("preamble.tex", "a.tex", "b.tex"):
            (self.work / name).write_text(name)
        self.manifest = {"version": 1, "context_sha256": "a" * 64,
                         "shared": ["preamble.tex"], "boxes": {
                             "A": {"source": "a.tex", "inputs": [], "depends_on": []},
                             "B": {"source": "b.tex", "inputs": [], "depends_on": ["A"]}}}
        self.cache = store.Store(self.root / "cache")
        self.artifacts = self.root / "artifacts"
        self.artifacts.mkdir()

    def prepare(self, parent=None, phase="dump", boxes=None):
        p = self.artifacts
        snapshot = store.deps.snapshot(self.work, self.manifest)
        names = snapshot["order"] if boxes is None else boxes
        audit = {"version": 1, "phase": phase, "boxes": names,
                 "context_sha256": self.manifest["context_sha256"],
                 "local": {"a.tex": snapshot["files"]["a.tex"]},
                 "external": {str(self.external): store.file_hash(self.external)},
                 "generated": {"base.fmt": parent} if parent else {},
                 "trace_sha256": "b" * 64, "outputs": ["candidate.fmt"]}
        fmt = p / "format.fmt"
        fmt.write_bytes(gzip.compress(store.encode(snapshot), mtime=0))
        (p / "snapshot.json").write_bytes(store.encode(snapshot))
        (p / "audit.json").write_bytes(store.encode(audit))
        self.receipt()

    def receipt(self, **overrides):
        p = self.artifacts
        receipt = {"version": 1, "format_sha256": store.file_hash(p / "format.fmt"),
                   "snapshot_sha256": store.file_hash(p / "snapshot.json"),
                   "audit_sha256": store.file_hash(p / "audit.json"),
                   "engine_sha256": store.file_hash(self.engine),
                   "dpi": 120, "pages": 1, "raster_exact": True,
                   "text_exact": True, "checkpoints_exact": True}
        receipt.update(overrides)
        (p / "validation.json").write_bytes(store.encode(receipt))

    def publish(self, expected=None):
        return self.cache.publish(expected, *(self.artifacts / n for n in store.FILES),
                                  self.engine)

    def initial(self):
        self.prepare()
        return self.publish()

    def edit(self, parent):
        old = self.cache.read(parent)[0]["files"]["format.fmt"]
        (self.work / "a.tex").write_text("edited")
        self.prepare(old, "update")

    def test_initial_and_incremental_publication(self):
        self.assertIsNone(self.cache.current_id())
        first = self.initial()
        self.assertEqual(self.cache.inspect(self.work, self.manifest, self.engine)["action"], "reuse")
        self.edit(first)
        self.assertEqual(self.cache.inspect(self.work, self.manifest, self.engine)["boxes"], ["A", "B"])
        second = self.publish(first)
        self.assertNotEqual(first, second)
        self.assertEqual(self.cache.current_id(), second)
        self.assertEqual(self.cache.read(second)[0]["parent"], first)
        self.cache.read(first)
        self.assertEqual(self.cache.inspect(self.work, self.manifest, self.engine)["action"], "reuse")

    def test_stale_writer_rejected(self):
        first = self.initial()
        self.edit(first)
        second = self.publish(first)
        with self.assertRaisesRegex(ValueError, "generation changed"):
            self.publish(first)
        self.assertEqual(self.cache.current_id(), second)

    def test_concurrent_writers_only_one_commits(self):
        first = self.initial()
        self.edit(first)
        barrier = Barrier(2)

        def writer():
            barrier.wait(timeout=5)
            try:
                return self.publish(first)
            except ValueError as error:
                self.assertIn("generation changed", str(error))
                return None

        with ThreadPoolExecutor(max_workers=2) as pool:
            jobs = [pool.submit(writer) for _ in range(2)]
            results = [job.result(timeout=10) for job in jobs]
        self.assertEqual(sum(r is not None for r in results), 1)
        self.assertEqual(self.cache.current_id(), next(r for r in results if r))
        self.cache.read(first)

    def test_shared_change_does_not_expose_reusable_format(self):
        self.initial()
        (self.work / "preamble.tex").write_text("new preamble")
        result = self.cache.inspect(self.work, self.manifest, self.engine)
        self.assertEqual(result["action"], "rebuild")
        self.assertNotIn("format", result)

    def test_audit_local_hash_mismatch_rejected(self):
        self.prepare()
        p = self.artifacts / "audit.json"
        audit = json.loads(p.read_text())
        audit["local"]["a.tex"] = "0" * 64
        p.write_bytes(store.encode(audit))
        self.receipt()
        with self.assertRaisesRegex(ValueError, "disagrees with snapshot"):
            self.publish()
        self.assertIsNone(self.cache.current_id())

    def test_bad_receipt_preserves_current(self):
        first = self.initial()
        self.edit(first)
        self.receipt(raster_exact=False)
        with self.assertRaisesRegex(ValueError, "equivalence"):
            self.publish(first)
        self.assertEqual(self.cache.current_id(), first)

    def test_receipt_must_bind_exact_artifacts(self):
        first = self.initial()
        self.edit(first)
        self.receipt(format_sha256="0" * 64)
        with self.assertRaisesRegex(ValueError, "bind"):
            self.publish(first)
        self.assertEqual(self.cache.current_id(), first)

    def test_wrong_parent_format_rejected(self):
        first = self.initial()
        self.edit(first)
        self.prepare("0" * 64, "update")
        with self.assertRaisesRegex(ValueError, "exact parent"):
            self.publish(first)
        self.assertEqual(self.cache.current_id(), first)

    def test_incomplete_update_rejected(self):
        first = self.initial()
        self.edit(first)
        old = self.cache.read(first)[0]["files"]["format.fmt"]
        self.prepare(old, "update", ["A"])
        with self.assertRaisesRegex(ValueError, "planned edits"):
            self.publish(first)

    def test_truncated_format_rejected(self):
        first = self.initial()
        self.edit(first)
        p = self.artifacts / "format.fmt"
        p.write_bytes(p.read_bytes()[:-5])
        self.receipt()
        with self.assertRaises((ValueError, EOFError, OSError)):
            self.publish(first)
        self.assertEqual(self.cache.current_id(), first)

    def test_failed_pointer_commit_preserves_old_entry(self):
        first = self.initial()
        self.edit(first)
        with patch.object(store.os, "replace", side_effect=OSError("injected crash before commit")):
            with self.assertRaisesRegex(OSError, "injected"):
                self.publish(first)
        self.assertEqual(self.cache.current_id(), first)
        self.cache.read(first)
        second = self.publish(first)
        self.assertEqual(self.cache.current_id(), second)

    def test_corrupted_published_format_rejected(self):
        first = self.initial()
        p = self.cache.entries / first / "format.fmt"
        p.write_bytes(b"corrupt")
        with self.assertRaisesRegex(ValueError, "artifact hash mismatch"):
            self.cache.inspect(self.work, self.manifest, self.engine)

    def test_changed_engine_and_package_invalidate(self):
        self.initial()
        self.external.write_text("new package")
        self.assertEqual(self.cache.inspect(self.work, self.manifest, self.engine)["action"], "rebuild")
        self.engine.write_bytes(b"changed")
        self.assertEqual(self.cache.inspect(self.work, self.manifest, self.engine)["reason"], "Engine changed")

    def test_external_observation_cannot_disappear(self):
        first = self.initial()
        self.edit(first)
        p = self.artifacts / "audit.json"
        audit = json.loads(p.read_text())
        audit["external"] = {}
        p.write_bytes(store.encode(audit))
        self.receipt()
        with self.assertRaisesRegex(ValueError, "dropped"):
            self.publish(first)

    def test_symlinked_artifact_rejected(self):
        self.prepare()
        p = self.artifacts / "format.fmt"
        p.rename(self.artifacts / "other.fmt")
        p.symlink_to(self.artifacts / "other.fmt")
        with self.assertRaisesRegex(ValueError, "nonregular"):
            self.publish()


if __name__ == "__main__":
    unittest.main()
