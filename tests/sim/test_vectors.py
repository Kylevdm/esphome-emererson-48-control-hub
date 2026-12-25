import ast
from contextlib import redirect_stdout
from io import StringIO
from pathlib import Path
from unittest import TestCase

from tools.r48_sim.__main__ import main
from tools.r48_sim.scenarios import SCENARIOS, render, vector_cases

ROOT = Path(__file__).resolve().parents[2]


class VectorTest(TestCase):
    def test_regenerate_every_synthetic_vector_byte_for_byte(self) -> None:
        folder = ROOT / "tests/vectors"
        cases = vector_cases()
        self.assertEqual({p.name for p in folder.iterdir()}, set(cases))
        for filename, case in cases.items():
            with self.subTest(filename=filename):
                saved = (folder / filename).read_bytes()
                self.assertTrue(saved.startswith(b"# synthetic r48-sim v1 "))
                self.assertEqual(render(*case).encode("ascii"), saved)

    def test_cli_prints_the_same_format(self) -> None:
        out = StringIO()
        with redirect_stdout(out):
            main(["list"])
        self.assertEqual(out.getvalue().splitlines(), list(SCENARIOS))
        out = StringIO()
        with redirect_stdout(out):
            main(["run", "steady", "--profile", "reply-little"])
        self.assertEqual(out.getvalue(), render("steady", "reply-little"))

    def test_runtime_import_allowlist(self) -> None:
        allowed = {"argparse", "dataclasses", "enum", "math", "struct", "typing"}
        local = {"codec", "electrical", "profile", "rectifier", "scenarios"}
        for path in (ROOT / "tools").rglob("*.py"):
            with self.subTest(path=path.name):
                for node in ast.walk(ast.parse(path.read_text(encoding="utf-8"))):
                    if isinstance(node, ast.Import):
                        for alias in node.names:
                            self.assertIn(alias.name, allowed)
                    elif isinstance(node, ast.ImportFrom):
                        if node.level:
                            self.assertEqual(path.parent, ROOT / "tools/r48_sim")
                            self.assertEqual(node.level, 1)
                            self.assertIn(node.module, local)
                        else:
                            self.assertIn(node.module, allowed)
                        self.assertNotIn("*", {alias.name for alias in node.names})
                    elif isinstance(node, ast.Attribute) and isinstance(node.value, ast.Name):
                        if node.value.id in allowed:
                            self.assertFalse(node.attr.startswith("_") or node.attr == "sys")
                    elif isinstance(node, ast.Name):
                        self.assertNotIn(node.id, {"__import__", "open", "eval", "exec", "__builtins__"})
