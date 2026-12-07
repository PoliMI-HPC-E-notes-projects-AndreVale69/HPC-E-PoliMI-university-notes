"""Conservative selection tests; timings here are synthetic test fixtures."""
import importlib.util
import json
from pathlib import Path
import subprocess as sp
import tempfile
import unittest
from unittest.mock import patch

spec = importlib.util.spec_from_file_location(
    "adaptive", Path(__file__).resolve().parents[1] / "latex-adaptive.py"
)
adaptive = importlib.util.module_from_spec(spec)
spec.loader.exec_module(adaptive)


class AdaptiveTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        root = Path(self.temp.name)
        self.repo = root / "repo"
        self.repo.mkdir()
        sp.run(["git", "init", "-q", str(self.repo)], check=True)
        self.source = self.repo / "main.tex"
        self.source.write_text("\\documentclass{article}\n\\begin{document}\nTest.\n\\end{document}\n")
        self.report_path = root / "report.json"
        self.report = {
            "version": 2, "dpi": 120,
            "tool_sha256": {"latex-build.sh": "fixture"},
            "environment_key": "environment",
            "documents": [{
                "document": "main.tex", "status": "complete",
                "runs": {
                    "stock": [{"seconds": v, "returncode": 0} for v in (10, 5, 5, 5)],
                    "cached": [{"seconds": v, "returncode": 0, "format_used": True}
                               for v in (12, 3, 3, 3)],
                },
                "comparisons": {
                    key: {"different_pages": [], "text_exact": True,
                          "checkpoint_differences": []}
                    for key in ("cold", "warm-1", "warm-2", "warm-3")
                },
                "calibration": {"preamble": adaptive.preamble_key(self.source),
                                "inputs": [["local", "fixture.sty"]],
                                "dependency_key": "dependency"},
            }],
        }
        for name, value in (("tools_key", self.report["tool_sha256"]),
                            ("environment_key", "environment"),
                            ("fingerprint", "dependency")):
            mock = patch.object(adaptive, name, return_value=value)
            mock.start()
            self.addCleanup(mock.stop)

    def choose(self):
        self.report_path.write_text(json.dumps(self.report))
        return adaptive.choose(self.source, self.report_path)[0]

    def test_select_calibrated(self):
        self.assertEqual(self.choose(), "auto")

    def test_body_edit(self):
        self.source.write_text(self.source.read_text().replace("Test.", "Edited body."))
        self.assertEqual(self.choose(), "auto")

    def test_preamble_edit(self):
        self.source.write_text(self.source.read_text().replace("{article}", "{report}"))
        self.assertEqual(self.choose(), "off")

    def test_changed_dependencies(self):
        adaptive.fingerprint.return_value = "different"
        self.assertEqual(self.choose(), "off")

    def test_changed_tools(self):
        adaptive.tools_key.return_value = {}
        self.assertEqual(self.choose(), "off")

    def test_changed_environment(self):
        adaptive.environment_key.return_value = "different"
        self.assertEqual(self.choose(), "off")

    def test_insufficient_resolution(self):
        self.report["dpi"] = 60
        self.assertEqual(self.choose(), "off")

    def test_missing_report(self):
        self.assertEqual(adaptive.choose(self.source, None)[0], "off")

    def test_missing_document(self):
        self.report["documents"] = []
        self.assertEqual(self.choose(), "off")

    def test_incomplete_measurements(self):
        self.report["documents"][0]["comparisons"].pop("warm-2")
        self.assertEqual(self.choose(), "off")

    def test_corrupt_report(self):
        self.report_path.write_text("{invalid")
        self.assertEqual(adaptive.choose(self.source, self.report_path)[0], "off")

    def test_slower_renderer(self):
        for run in self.report["documents"][0]["runs"]["cached"]:
            run["seconds"] = 10
        self.assertEqual(self.choose(), "off")


if __name__ == "__main__":
    unittest.main()
