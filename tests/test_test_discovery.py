"""A repeated test method silently replaces earlier regression coverage."""
import ast
from pathlib import Path
import unittest

ROOT = Path(__file__).resolve().parent


class TestDiscoveryTests(unittest.TestCase):
    def test_test_method_names_are_unique_within_each_class(self):
        for path in ROOT.glob('test_*.py'):
            tree = ast.parse(path.read_text())
            for node in ast.walk(tree):
                if not isinstance(node, ast.ClassDef):
                    continue
                names = set()
                for method in node.body:
                    if not isinstance(method, (ast.FunctionDef, ast.AsyncFunctionDef)):
                        continue
                    if method.name.startswith('test_'):
                        self.assertNotIn(method.name, names,
                                         f'{path.name}:{method.lineno}: duplicate {node.name}.{method.name}')
                        names.add(method.name)
