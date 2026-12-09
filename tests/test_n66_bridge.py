"""The kernel's GPIO bridge must be independent of the host compiler."""

import ast
import hashlib
import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch


ROOT = Path(__file__).resolve().parents[1]


class BridgeTests(unittest.TestCase):
    def loader(self, root=ROOT):
        tree = ast.parse((ROOT / "scripts/relink_baseband_mav13.py").read_text())
        source = next(node.value for node in tree.body if isinstance(node, ast.Assign)
                      and any(isinstance(target, ast.Name) and target.id == "D2255_BRIDGE_C"
                              for target in node.targets))
        function = next(node for node in tree.body if isinstance(node, ast.FunctionDef)
                        and node.name == "load_d2255_bridge")
        namespace = {"ROOT_DIR": root, "D2255_BRIDGE_C": ast.literal_eval(source),
                     "hashlib": hashlib, "json": json}
        exec(compile(ast.Module(body=[function], type_ignores=[]), "bridge-loader", "exec"), namespace)
        return namespace["load_d2255_bridge"]

    def test_uses_verified_code_without_running_a_compiler(self):
        with patch("subprocess.run", side_effect=AssertionError("host compiler invoked")):
            code, noop, call = self.loader()()
        self.assertEqual((len(code), noop, call), (384, 0, 4))
        self.assertEqual(hashlib.sha256(code).hexdigest(),
                         "8f8300a6814c30267d8c911139fc2a2766c21deab6ad703a8fe20f773fbffbf9")

    def test_changed_bridge_is_rejected(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            (root / "assets").mkdir()
            data = json.loads((ROOT / "assets/d2255_bridge.json").read_text())
            code = bytearray.fromhex(data["code_hex"])
            code[0] ^= 1
            data["code_hex"] = code.hex()
            (root / "assets/d2255_bridge.json").write_text(json.dumps(data))
            with self.assertRaisesRegex(ValueError, "code changed"):
                self.loader(root)()
