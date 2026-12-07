"""Regression tests for the dependency recorder's transient probe handling."""
import importlib.util
import json
import os
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

spec = importlib.util.spec_from_file_location(
    "fmt_deps", Path(__file__).resolve().parents[1] / "latex-fmt-deps.py"
)
deps = importlib.util.module_from_spec(spec)
spec.loader.exec_module(deps)


class ProbeTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        old = Path.cwd()
        self.addCleanup(os.chdir, old)
        os.chdir(self.temp.name)
        Path("main.tex").write_text("fixture")
        Path("ifplatform.sty").write_bytes(
            rb'\edef\ip@file{\jobname.w18}' + b"\n"
            + rb'\ShellEscape{uname -s > "\ip@file"}' + b"\n"
            + rb'\CatchFileDef\@tempa{\ip@file}{}' + b"\n"
            + rb'\ShellEscape{rm -- "\ip@file"}'
        )

    def capture(self, *inputs):
        Path("main.fls").write_text("INPUT main.tex\n" + "".join(
            "INPUT " + i + "\n" for i in inputs
        ))
        deps.capture("main.tex", "main.fls", "manifest.json")
        return json.loads(Path("manifest.json").read_text())

    @patch.object(deps.platform, "system", return_value="Linux")
    def test_recognized_probe(self, _):
        result = self.capture("ifplatform.sty", "main.w18")
        self.assertIn(["platform-probe", str(Path("ifplatform.sty").resolve())], result)

    @patch.object(deps.platform, "system", return_value="Linux")
    def test_other_missing_input_rejected(self, _):
        with self.assertRaises(ValueError):
            self.capture("ifplatform.sty", "other.w18")

    @patch.object(deps.platform, "system", return_value="Linux")
    def test_unknown_provider_rejected(self, _):
        Path("ifplatform.sty").write_text("unknown package")
        with self.assertRaises(ValueError):
            self.capture("ifplatform.sty", "main.w18")

    @patch.object(deps.platform, "system", return_value="Linux")
    def test_missing_provider_rejected(self, _):
        with self.assertRaises(ValueError):
            self.capture("main.w18")

    @patch.object(deps.platform, "system", return_value="Darwin")
    def test_unvalidated_platform_rejected(self, _):
        with self.assertRaises(ValueError):
            self.capture("ifplatform.sty", "main.w18")


if __name__ == "__main__":
    unittest.main()
