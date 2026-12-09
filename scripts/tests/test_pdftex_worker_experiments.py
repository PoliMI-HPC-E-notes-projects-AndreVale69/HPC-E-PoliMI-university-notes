"""Tests for worker sweep ordering and explicit edit validation."""
import importlib.util
from pathlib import Path
import tempfile
import unittest

SCRIPTS = Path(__file__).resolve().parents[1]
def load(name):
    spec = importlib.util.spec_from_file_location(name,SCRIPTS/(name+".py"))
    module=importlib.util.module_from_spec(spec);spec.loader.exec_module(module)
    return module

sweep=load("pdftex-worker-sweep")
edits=load("pdftex-edit-benchmark")

class ExperimentTests(unittest.TestCase):
    def test_rotate(self):
        self.assertEqual(sweep.order([3,6,9,12],1),[6,9,12,3])
        self.assertEqual(sweep.order([3,6],2),[3,6])
    def test_validate(self):
        c={"different_pages":[],"text_exact":True,"checkpoint_differences":[]}
        self.assertTrue(sweep.validated(c,{"passed":True}))
        self.assertFalse(sweep.validated(c,{"passed":False}))
    def test_edit_once(self):
        with tempfile.TemporaryDirectory() as tmp:
            root=Path(tmp);p=root/"a.tex";p.write_text("before")
            edit={"name":"body","file":"a.tex","old":"before","new":"after"}
            edits.apply_edit(root,edit)
            self.assertEqual(p.read_text(),"after")
            with self.assertRaises(ValueError):edits.apply_edit(root,edit)
    def test_reject_ambiguous_and_external(self):
        with tempfile.TemporaryDirectory() as tmp:
            root=Path(tmp);p=root/"a.tex";p.write_text("old old")
            for file in ("a.tex","../outside.tex","missing.tex"):
                with self.assertRaises(ValueError):edits.apply_edit(root,{"name":"test","file":file,"old":"old","new":"new"})
            self.assertEqual(p.read_text(),"old old")
