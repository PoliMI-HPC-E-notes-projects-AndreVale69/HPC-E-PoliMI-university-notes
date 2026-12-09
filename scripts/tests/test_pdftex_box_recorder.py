"""Regression tests for explicit native-box recorder audits."""
import importlib.util
import tempfile
import unittest
from pathlib import Path

SCRIPT = Path(__file__).resolve().parents[1] / "pdftex-box-recorder.py"
spec = importlib.util.spec_from_file_location("box_recorder", SCRIPT)
recorder = importlib.util.module_from_spec(spec)
spec.loader.exec_module(recorder)


class RecorderTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        base = Path(self.temp.name).resolve()
        self.root = base / "work"
        self.root.mkdir()
        self.external = base / "texlive"
        self.external.mkdir()
        self.package = self.external / "package.sty"
        self.package.write_text("package")
        for name in ("preamble.tex", "a.tex", "b.tex", "resource.tex", "base.fmt",
                     "update.tex", "loader.ltx"):
            (self.root / name).write_text(name)
        self.trace = self.root / "run.fls"
        self.manifest = {
            "version": 1, "context_sha256": "a" * 64,
            "shared": ["preamble.tex"],
            "boxes": {
                "A": {"source": "a.tex", "inputs": ["resource.tex"], "depends_on": []},
                "B": {"source": "b.tex", "inputs": [], "depends_on": ["A"]},
            },
        }

    def write_trace(self, *lines):
        self.trace.write_text("PWD " + str(self.root) + "\n" + "\n".join(lines) + "\n")

    def audit(self, phase="dump", boxes=(), generated=(), roots=None):
        return recorder.audit(self.root, self.manifest, self.trace, phase,
                              list(boxes), list(generated),
                              [self.external] if roots is None else roots)

    def test_dump_deduplicates_and_hashes(self):
        self.write_trace("INPUT preamble.tex", "INPUT ./a.tex", "INPUT a.tex",
                         "INPUT loader.ltx", f"INPUT {self.package}", "OUTPUT full.fmt")
        result = self.audit(generated=["loader.ltx"])
        self.assertEqual(set(result["local"]), {"preamble.tex", "a.tex"})
        self.assertEqual(set(result["external"]), {str(self.package)})
        self.assertEqual(set(result["generated"]), {"loader.ltx"})
        self.assertEqual(result["outputs"], ["full.fmt"])

    def test_update_accepts_only_selected_box_inputs(self):
        self.write_trace("INPUT base.fmt", "INPUT a.tex", "INPUT resource.tex",
                         "OUTPUT updated.fmt")
        result = self.audit("update", ["A"], ["base.fmt"])
        self.assertEqual(set(result["local"]), {"a.tex", "resource.tex"})
        self.assertEqual(result["boxes"], ["A"])
        self.write_trace("INPUT base.fmt", "INPUT b.tex")
        with self.assertRaisesRegex(ValueError, "Undeclared"):
            self.audit("update", ["A"], ["base.fmt"])

    def test_generated_inputs_must_be_present(self):
        self.write_trace("INPUT a.tex")
        with self.assertRaisesRegex(ValueError, "absent"):
            self.audit(generated=["loader.ltx"])

    def test_generated_cannot_exempt_declared_file(self):
        self.write_trace("INPUT a.tex")
        with self.assertRaisesRegex(ValueError, "exempt"):
            self.audit(generated=["a.tex"])

    def test_other_box_input_cannot_be_exempted(self):
        self.write_trace("INPUT base.fmt", "INPUT b.tex")
        with self.assertRaisesRegex(ValueError, "exempt"):
            self.audit("update", ["A"], ["base.fmt", "b.tex"])

    def test_update_requires_recorded_format(self):
        self.write_trace("INPUT a.tex")
        with self.assertRaisesRegex(ValueError, "input format"):
            self.audit("update", ["A"])

    def test_unknown_local_and_external_rejected(self):
        (self.root / "unknown.tex").write_text("unknown")
        self.write_trace("INPUT unknown.tex")
        with self.assertRaisesRegex(ValueError, "Undeclared"):
            self.audit()
        self.write_trace(f"INPUT {self.package}")
        with self.assertRaisesRegex(ValueError, "Undeclared"):
            self.audit(roots=[])

    def test_missing_and_symlinked_inputs_rejected(self):
        self.write_trace("INPUT a.tex")
        (self.root / "a.tex").unlink()
        with self.assertRaisesRegex(ValueError, "Missing"):
            self.audit()
        (self.root / "a.tex").symlink_to(self.root / "b.tex")
        with self.assertRaisesRegex(ValueError, "Symlink"):
            self.audit()

    def test_read_write_overlap_and_external_output_rejected(self):
        self.write_trace("INPUT a.tex", "OUTPUT a.tex")
        with self.assertRaisesRegex(ValueError, "same path"):
            self.audit()
        self.write_trace("INPUT a.tex", f"OUTPUT {self.external}/other")
        with self.assertRaisesRegex(ValueError, "outside"):
            self.audit()

    def test_malformed_trace_and_wrong_pwd(self):
        for text in ("INPUT a.tex\n", f"PWD {self.external}\nINPUT a.tex\n",
                     f"PWD {self.root}\nBOGUS file\n"):
            self.trace.write_text(text)
            with self.assertRaises(ValueError):
                self.audit()

    def test_external_root_must_be_narrow(self):
        self.write_trace("INPUT a.tex")
        with self.assertRaisesRegex(ValueError, "narrow"):
            self.audit(roots=[self.root.parent])

    def test_previous_external_files_retained_and_verified(self):
        self.write_trace("INPUT a.tex", f"INPUT {self.package}")
        prior = self.audit()["external"]
        self.assertEqual(recorder.merge_external(prior, {}), prior)
        recorder.verify_external(prior)
        self.package.write_text("changed")
        with self.assertRaisesRegex(ValueError, "changed"):
            recorder.verify_external(prior)
        with self.assertRaisesRegex(ValueError, "changed"):
            recorder.merge_external(prior, {str(self.package): "b" * 64})


if __name__ == "__main__":
    unittest.main()
