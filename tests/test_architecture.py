import ast
import base64
import hashlib
import unittest
from importlib.metadata import distribution
from pathlib import Path


class Architecture(unittest.TestCase):
    def test_boundaries(self):
        for root in ("src", "plugins", "examples"):
            for path in Path(root).rglob("*.py"):
                tree = ast.parse(path.read_text())
                for node in ast.walk(tree):
                    if isinstance(node, (ast.Import, ast.ImportFrom)):
                        module = getattr(node, "module", "") or ""
                        for item in node.names:
                            parts = (module + "." + item.name).strip(".").split(".")
                            if root == "plugins":
                                self.assertNotEqual(parts[0], "agentbase", path)
                            if parts[0] == "agentscope":
                                self.assertFalse(any(p.startswith("_") for p in parts), path)
                    if isinstance(node, ast.Attribute):
                        self.assertFalse(node.attr.startswith("_") and node.attr != "__init__", path)
                        if isinstance(node.ctx, ast.Store):
                            self.assertIsInstance(node.value, ast.Name, path)
                            self.assertEqual(node.value.id, "self", path)
                    if isinstance(node, ast.Call):
                        self.assertNotIn(ast.unparse(node.func), {"setattr", "delattr", "exec", "eval",
                                                                 "patch", "patch.object"}, path)

    def test_distribution(self):
        count = 0
        for path in distribution("agentscope").files:
            if path.suffix == ".py" and path.hash:
                digest = hashlib.new(path.hash.mode, path.read_binary()).digest()
                self.assertEqual(base64.urlsafe_b64encode(digest).decode().rstrip("="),
                                 path.hash.value, path)
                count += 1
        self.assertGreater(count, 0)
