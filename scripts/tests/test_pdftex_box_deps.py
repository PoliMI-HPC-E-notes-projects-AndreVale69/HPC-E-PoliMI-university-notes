"""Regression tests for conservative explicit box dependency invalidation."""
import copy
import importlib.util
from pathlib import Path
import tempfile
import unittest

spec = importlib.util.spec_from_file_location(
    "box_deps", Path(__file__).resolve().parents[1] / "pdftex-box-deps.py")
deps = importlib.util.module_from_spec(spec)
spec.loader.exec_module(deps)


class GraphTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)
        for file in ("preamble.tex", "a.tex", "b.tex", "c.tex", "image.pdf", "style.tex"):
            (self.root / file).write_text(file)
        self.graph = {"version": 1, "context_sha256": "a" * 64,
                      "shared": ["preamble.tex", "style.tex"],
                      "boxes": {
                          "A": {"source": "a.tex", "inputs": ["image.pdf"], "depends_on": []},
                          "B": {"source": "b.tex", "inputs": [], "depends_on": ["A"]},
                          "C": {"source": "c.tex", "inputs": [], "depends_on": []}}}
        self.old = deps.snapshot(self.root, self.graph)

    def plan(self, graph=None):
        return deps.plan(self.old, deps.snapshot(self.root, graph or self.graph))

    def test_unchanged(self):
        self.assertEqual(self.plan()["action"], "reuse")
        self.assertEqual(self.plan()["boxes"], [])

    def test_source_change_propagates(self):
        (self.root / "a.tex").write_text("edited")
        result = self.plan()
        self.assertEqual(result["action"], "update")
        self.assertEqual(result["boxes"], ["A", "B"])
        self.assertEqual(result["changed_files"], ["a.tex"])

    def test_resource_change_propagates(self):
        (self.root / "image.pdf").write_text("new bytes")
        self.assertEqual(self.plan()["boxes"], ["A", "B"])

    def test_independent_change_is_local(self):
        (self.root / "c.tex").write_text("edited")
        self.assertEqual(self.plan()["boxes"], ["C"])

    def test_shared_change_rebuilds_everything(self):
        (self.root / "style.tex").write_text("new style")
        result = self.plan()
        self.assertEqual(result["action"], "rebuild")
        self.assertEqual(set(result["boxes"]), {"A", "B", "C"})

    def test_context_or_topology_change_rebuilds(self):
        graph = copy.deepcopy(self.graph)
        graph["context_sha256"] = "b" * 64
        self.assertEqual(self.plan(graph)["action"], "rebuild")
        graph = copy.deepcopy(self.graph)
        graph["boxes"]["B"]["depends_on"] = []
        self.assertEqual(self.plan(graph)["action"], "rebuild")

    def test_removed_box_rebuilds(self):
        graph = copy.deepcopy(self.graph)
        del graph["boxes"]["C"]
        self.assertEqual(self.plan(graph)["action"], "rebuild")
        self.assertEqual(set(self.plan(graph)["boxes"]), {"A", "B"})

    def test_cycles_and_unknown_dependencies_rejected(self):
        for value in (["B"], ["Missing"], ["A"]):
            graph = copy.deepcopy(self.graph)
            graph["boxes"]["A"]["depends_on"] = value
            with self.subTest(value=value), self.assertRaises(ValueError):
                deps.snapshot(self.root, graph)

    def test_invalid_paths_rejected(self):
        for name in ("../outside", "/tmp/file", "a//b", "./a.tex", "a/../b", "a\\b"):
            graph = copy.deepcopy(self.graph)
            graph["boxes"]["A"]["source"] = name
            with self.subTest(name=name), self.assertRaises(ValueError):
                deps.snapshot(self.root, graph)

    def test_missing_dependency_rejected(self):
        (self.root / "image.pdf").unlink()
        with self.assertRaisesRegex(ValueError, "Missing"):
            self.plan()

    def test_symlink_rejected_even_within_root(self):
        (self.root / "image.pdf").unlink()
        (self.root / "image.pdf").symlink_to(self.root / "a.tex")
        with self.assertRaisesRegex(ValueError, "Symlinked"):
            self.plan()

    def test_symlinked_parent_rejected(self):
        (self.root / "dir").symlink_to(self.root, target_is_directory=True)
        graph = copy.deepcopy(self.graph)
        graph["boxes"]["A"]["source"] = "dir/a.tex"
        with self.assertRaisesRegex(ValueError, "Symlinked"):
            self.plan(graph)

    def test_corrupt_state_rejected(self):
        self.old["files"].pop("image.pdf")
        with self.assertRaisesRegex(ValueError, "Incomplete"):
            self.plan()

    def test_order_is_topological_and_independent_of_manifest_order(self):
        graph = copy.deepcopy(self.graph)
        graph["boxes"] = dict(reversed(list(graph["boxes"].items())))
        current = deps.snapshot(self.root, graph)
        self.assertEqual(current, self.old)
        self.assertLess(current["order"].index("A"), current["order"].index("B"))


if __name__ == "__main__":
    unittest.main()
