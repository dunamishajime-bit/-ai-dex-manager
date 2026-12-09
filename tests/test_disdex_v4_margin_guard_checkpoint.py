import ast
import json
import os
from pathlib import Path
import tempfile
import unittest


class V4MarginGuardCheckpointTests(unittest.TestCase):
    def test_shared_checkpoint_remains_valid_json_for_the_next_preorder_check(self):
        source = Path(__file__).resolve().parents[1] / "scripts/disdex_v13d_v11eq_stock_live_engine.py"
        function = next(node for node in ast.parse(source.read_bytes()).body
                        if isinstance(node, ast.FunctionDef) and node.name == "atomic_write_shared_json")
        namespace = {"Path": Path, "json": json, "os": os, "tempfile": tempfile}
        exec(compile(ast.Module(body=[function], type_ignores=[]), str(source), "exec"), namespace)
        with tempfile.TemporaryDirectory() as directory:
            state = Path(directory) / "guard-live.json"
            namespace[function.name](state, {"stage": "HEALTHY"})
            self.assertEqual(json.loads(state.read_bytes()), {"stage": "HEALTHY"})
