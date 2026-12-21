import copy
import sys
import types
import unittest
from pathlib import Path
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts/ops/deploy"))
if sys.platform == "win32":
    sys.modules.setdefault("fcntl", types.SimpleNamespace(LOCK_EX=2, LOCK_SH=1, LOCK_NB=4, LOCK_UN=8))

import disdex_v4_hype_contention_overlay as subject


class V4ContentionOverlayTests(unittest.TestCase):
    def test_replaces_only_engine_projection_and_immutable_startup_hashes(self):
        v4 = subject.v4
        initial = {"runners": [{"scope": v4.SCOPE, "sha": v4.SOURCE, "unit": v4.UNIT, "artifacts": [
            ["/existing/permit.json", "approved"], ["/existing/TIME37.json", "still-current"]]},
            {"scope": "HYPE_TREND_LONG", "sha": "peer", "artifacts": [["/peer/stop8.json", "unchanged"]]}]}
        engine, cycle = subject.ENGINE, subject.ORDER_CYCLE
        old_dir, new_dir = v4.ARTIFACTS / "old", v4.ARTIFACTS / "new"
        old_payload, new_payload = {engine: b"old engine", cycle: b"old cycle"}, b"new engine"
        sha = v4.gate.sha256
        plan = {"baseSha256": {engine: sha(old_payload[engine])},
                "preservedSha256": {cycle: sha(old_payload[cycle])},
                "filesSha256": {engine: sha(new_payload)}}
        old_dropin, _ = v4.render(initial, old_payload, old_dir)
        before = copy.deepcopy(initial)
        result, dropin, payloads = subject.replacement(plan, initial, old_dropin, new_dir, new_payload)
        self.assertEqual(initial, before)
        self.assertEqual(result["runners"][1], before["runners"][1])
        self.assertEqual(result["runners"][0]["artifacts"][:2], before["runners"][0]["artifacts"][:2])
        self.assertEqual(len(result["runners"][0]["artifacts"]), len(before["runners"][0]["artifacts"]))
        self.assertIn(str(old_dir / (Path(cycle).name + ".src")).encode(), dropin)
        self.assertIn(str(new_dir / (Path(engine).name + ".src")).encode(), dropin)
        self.assertEqual(set(payloads), {new_dir / (Path(engine).name + ".src"), new_dir / "sha256sums"})
        self.assertNotIn(str(old_dir / (Path(engine).name + ".src")), dict(result["runners"][0]["artifacts"]))
        with self.assertRaisesRegex(ValueError, "V4_CONTENTION_RUNNER_PIN_INVALID"):
            subject.replacement(plan, initial, old_dropin + b"modified", new_dir, new_payload)
        with self.assertRaisesRegex(ValueError, "V4_CONTENTION_BASE_HASH_CHANGED"):
            subject.replacement({**plan, "baseSha256": {engine: "wrong"}}, initial, old_dropin, new_dir, new_payload)


if __name__ == "__main__":
    unittest.main()
