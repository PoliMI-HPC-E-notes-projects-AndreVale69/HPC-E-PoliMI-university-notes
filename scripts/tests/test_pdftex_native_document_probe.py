"""Line-preserving transformation is restricted to explicit research spans."""
import importlib.util
from pathlib import Path
import unittest

spec=importlib.util.spec_from_file_location(
    "probe",Path(__file__).resolve().parents[1]/"pdftex-native-document-probe.py")
probe=importlib.util.module_from_spec(spec);spec.loader.exec_module(probe)

class TransformTests(unittest.TestCase):
    def test_preserve_line_numbers_and_suffix_without_final_newline(self):
        source="Before\n  \\begin{quantikz}\n    \\gate{H}&\\qw\n  \\end{quantikz}\nAfter"
        padded,replay=probe.transform(source,2,4)
        self.assertEqual(padded.splitlines()[1],r"  \begin{quantikz}")
        self.assertEqual(padded.splitlines()[3],r"  \end{quantikz}%")
        self.assertEqual(replay.splitlines()[0],"Before")
        self.assertEqual(replay.splitlines()[4],"After")
        self.assertEqual(len(replay.splitlines()),len(source.splitlines()))
        self.assertTrue(replay.endswith("After"))
    def test_reject_partial_or_inline_spans(self):
        for source in (r"text \begin{quantikz}"+"\n"+r"\end{quantikz}"+"\n",
                       r"\begin{tikzpicture}"+"\n"+r"\end{tikzpicture}"+"\n",
                       r"\begin{quantikz}"+"\n"+r"\end{quantikz}"):
            with self.subTest(source=source), self.assertRaises(ValueError):
                probe.transform(source,1,2)
    def test_reject_crlf(self):
        with self.assertRaises(ValueError):
            probe.transform("\\begin{quantikz}\r\n\\end{quantikz}\r\n",1,2)
