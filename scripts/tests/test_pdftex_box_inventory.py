"""Lexical inventory regression tests (not TeX eligibility proofs)."""
import importlib.util
from pathlib import Path
import unittest

spec = importlib.util.spec_from_file_location(
    "inventory", Path(__file__).resolve().parents[1] / "pdftex-box-inventory.py")
inventory = importlib.util.module_from_spec(spec)
spec.loader.exec_module(inventory)

PICTURE = r"\begin{tikzpicture}\draw (0,0)--(1,1);\end{tikzpicture}"


class InventoryTests(unittest.TestCase):
    def inspect(self, source):
        return inventory.inspect(source, "source.tex")

    def test_simple_picture_and_line_numbers(self):
        rows, issues = self.inspect("% comment\n\n"+PICTURE+"\n")
        self.assertEqual(len(rows), 1)
        self.assertEqual(rows[0]["line_start"], 3)
        self.assertEqual(rows[0]["line_end"], 3)
        self.assertEqual(rows[0]["classification"], "simple_candidate")
        self.assertEqual(issues, [])

    def test_comment_and_literal_examples_ignored(self):
        source = ("%" + PICTURE + "\n" + r"\begin{verbatim}" + "\n" +
                  PICTURE + "\n" + r"\end{verbatim}" + "\n" +
                  r"\verb|" + PICTURE + "|\n" + PICTURE)
        rows, issues = self.inspect(source)
        self.assertEqual(len(rows), 1)
        self.assertEqual(rows[0]["line_start"], 6)
        self.assertEqual(issues, [])

    def test_escaped_percent_and_linebreak_comment(self):
        rows, _ = self.inspect(r"\% literal " + PICTURE)
        self.assertEqual(len(rows), 1)
        rows, _ = self.inspect(r"\\%" + PICTURE)
        self.assertEqual(rows, [])

    def test_escaped_control_sequence_not_environment(self):
        rows, issues = self.inspect(r"\\begin{tikzpicture}\\end{tikzpicture}")
        self.assertEqual(rows, [])
        self.assertEqual(issues, [])

    def test_layout_and_context_hints(self):
        rows, _ = self.inspect(r"\tikzsetnextfilename{figure}" + "\n" +
                               r"\tikzwidth{\linewidth}" + "\n" + PICTURE)
        self.assertEqual(rows[0]["name_hint"], "figure")
        self.assertIn("preceding_context_hint", rows[0]["reasons"])
        self.assertEqual(rows[0]["classification"], "review")

    def test_dynamic_state_and_external_inputs(self):
        rows, _ = self.inspect(PICTURE.replace(r"\draw", r"\input{other.tex}\node{\ref{label}};\draw"))
        self.assertIn("dynamic_state", rows[0]["reasons"])
        self.assertIn("file_or_data_input", rows[0]["reasons"])

    def test_unknown_macro_needs_review(self):
        rows, _ = self.inspect(PICTURE.replace(r"\draw", r"\customdraw"))
        self.assertIn("customdraw", rows[0]["unreviewed_commands"])
        self.assertEqual(rows[0]["classification"], "review")

    def test_nested_and_unmatched_environments_flagged(self):
        rows, issues = self.inspect(r"\begin{tikzpicture}\begin{quantikz}\qw\end{quantikz}\end{tikzpicture}")
        self.assertEqual(len(rows), 1)
        self.assertIn("nested_figure_environment", issues)
        self.assertEqual(rows[0]["classification"], "review")
        rows, issues = self.inspect(r"\begin{tikzpicture}")
        self.assertEqual(rows, [])
        self.assertIn("unterminated_figure_environment", issues)

    def test_literal_unterminated_is_not_candidate(self):
        rows, issues = self.inspect(r"\begin{minted}{latex}" + "\n" + PICTURE)
        self.assertEqual(rows, [])
        self.assertIn("unterminated_literal_environment", issues)


if __name__ == "__main__":
    unittest.main()
