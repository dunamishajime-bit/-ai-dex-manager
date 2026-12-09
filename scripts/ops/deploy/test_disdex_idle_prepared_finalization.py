import copy
import json
from pathlib import Path
import sys
import types
import unittest
from unittest.mock import patch

if sys.platform == "win32":
    sys.modules.setdefault("fcntl", types.SimpleNamespace(LOCK_EX=2, LOCK_SH=1, LOCK_NB=4, LOCK_UN=8))

import disdex_idle_prepared_finalization as stage
import disdex_q102_guard_cutover as cutover

ROOT = Path(__file__).resolve().parents[3]
PLAN_PATH = ROOT / "docs/implementation/idle-peer-guard/plan.json"


class IdlePreparedStageTests(unittest.TestCase):
    def setUp(self):
        self.plan = json.loads(PLAN_PATH.read_bytes())
        self.original = self.plan["preparedIdle"]["originalPlan"]
        self.marker = Path("/etc/disdex/runner-order-enable/bundles/fixture.active.json")
        self.target = {"scope": stage.SCOPE, "artifacts": [[str(self.marker), "a" * 64], ["/idle.conf", "b" * 64]]}
        self.peer = {"scope": "V12_V4", "artifacts": [[str(self.marker), "c" * 64], ["/v4.conf", "d" * 64]]}

    def test_stage_plan_attests_the_original_and_keeps_idles_child_scope(self):
        self.assertEqual(stage.gate.sha256(stage.gate.canonical(self.original) + b"\n"), stage.ORIGINAL)
        cutover.validate_plan(self.plan)
        for field, value in (("childPlanSha256", "a" * 64), ("sourceSha", "a" * 40), ("scope", "V52")):
            changed = {**self.plan, field: value}
            with self.assertRaises(ValueError):
                cutover.validate_plan(changed)
        altered = copy.deepcopy(self.plan)
        altered["preparedIdle"]["runId"] = "1"
        with self.assertRaises(ValueError):
            cutover.validate_plan(altered)

    def test_only_idle_marker_is_omitted_from_prepublication_checks(self):
        plan = {"runners": [self.target, self.peer]}
        verified = stage.without_marker(plan, self.marker)
        self.assertEqual(verified["runners"], [{"scope": stage.SCOPE, "artifacts": [["/idle.conf", "b" * 64]]}, self.peer])
        self.assertEqual(len(plan["runners"][0]["artifacts"]), 2)
        with self.assertRaisesRegex(ValueError, "IDLE_PREPARED_MARKER_ARTIFACT_INVALID"):
            stage.without_marker(verified, self.marker)

    def test_a_nonflat_signed_venue_response_blocks_without_publishing(self):
        with (
            patch.object(stage, "assert_current_scope", return_value="checked"),
            patch.object(stage.gate, "_safe_flat_get", return_value={"positions": 1, "orders": 1}),
        ):
            with self.assertRaisesRegex(ValueError, "IDLE_PREPARED_SIGNED_ACCOUNT_NOT_FLAT"):
                stage.preflight(self.plan)
        with (
            patch.object(stage, "assert_current_scope", return_value="checked"),
            patch.object(stage.gate, "_safe_flat_get", return_value={"positions": 0, "orders": 0}),
        ):
            snapshot, proof = stage.preflight(self.plan)
        self.assertEqual(snapshot, "checked")
        self.assertEqual(proof["scope"], stage.SCOPE)
        self.assertEqual([proof[key] for key in ("ordersSent", "cancelsSent", "positionChangesSent")], [0, 0, 0])


if __name__ == "__main__":
    unittest.main()
