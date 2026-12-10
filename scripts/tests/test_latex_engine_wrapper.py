"""Tests for pinned isolated engine wrappers."""
import importlib.util
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch
spec=importlib.util.spec_from_file_location("wrapper",Path(__file__).resolve().parents[1]/"latex-engine-wrapper.py")
wrapper=importlib.util.module_from_spec(spec);spec.loader.exec_module(wrapper)
class WrapperTests(unittest.TestCase):
    def test_pinned_launcher(self):
        env={k:"/path with spaces" for k in wrapper.KEYS}
        s=wrapper.launcher(Path("/engine with spaces"),"a"*64,env,"pdflatex")
        self.assertIn("exec '/engine with spaces' -progname=pdflatex -no-mktex=fmt -fmt=pdflatex",s)
        self.assertIn('export TEXMFCNF=\'/path with spaces\'',s)
        self.assertIn("Experimental pdfTeX binary changed",s)
        self.assertNotIn("-fmt=pdflatex",wrapper.launcher(Path("/engine"),"a"*64,env,"pdftex"))
    def test_install_refuses_overwrite(self):
        with tempfile.TemporaryDirectory() as tmp:
            root=Path(tmp);engine=root/"engine";engine.write_bytes(b"engine")
            out=root/"bin"
            with patch.object(wrapper.fastdump,"validate",return_value={k:"/tex" for k in wrapper.KEYS}):
                m=wrapper.install(engine,out)
                self.assertEqual(m["engine_sha256"],wrapper.digest(engine))
                self.assertTrue((out/"pdftex").stat().st_mode & 0o111)
                with self.assertRaises(ValueError):wrapper.install(engine,out)
