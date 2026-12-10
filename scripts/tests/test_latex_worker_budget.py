import importlib.util
from pathlib import Path
import unittest
spec=importlib.util.spec_from_file_location("budget",Path(__file__).resolve().parents[1]/"latex-worker-budget.py")
m=importlib.util.module_from_spec(spec);spec.loader.exec_module(m)
class BudgetTests(unittest.TestCase):
    def test_cpu_limit(self):
        self.assertEqual(m.budget(12,10*1024*m.MIB),12)
    def test_memory_limit(self):
        self.assertEqual(m.budget(12,3*1024*m.MIB),4)
    def test_low_memory(self):
        self.assertEqual(m.budget(12,256*m.MIB),1)
    def test_invalid(self):
        with self.assertRaises(ValueError):m.budget(0,0)
