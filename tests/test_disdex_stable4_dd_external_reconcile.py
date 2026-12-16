import hashlib
import importlib
import json
from pathlib import Path
import sys
from unittest import TestCase
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts/ops/deploy"))
repair = importlib.import_module("disdex_stable4_dd_external_reconcile")


class ExternalDdRepairTests(TestCase):
    def test_unbound_plan_stops_before_vps_access(self):
        with patch.object(repair, "checked_release") as read:
            with self.assertRaisesRegex(RuntimeError, "DD_EXTERNAL_EXACT_PLAN_REQUIRED"):
                repair.install_external_reconciliation(
                    {**repair.PLAN, "writerRuntimeSha": "f" * 40}, None, "1", preview=False, reauthorize=None,
                )
            read.assert_not_called()

    def test_rollback_never_discards_new_signed_activity(self):
        original = {"orders": {}, "fills": {}, "income": {}}
        path = repair.STATE / "private-book.json"
        backup = {path: ({"uid": 1000}, json.dumps(original).encode())}
        with patch.object(repair, "read_accounting_file", return_value=json.dumps(original).encode()):
            repair.verify_rollback_accounting(backup)
        with patch.object(repair, "read_accounting_file",
                          return_value=json.dumps({**original, "income": {"new": {}}}).encode()):
            with self.assertRaisesRegex(RuntimeError, "DD_EXTERNAL_ROLLBACK_NEW_ACCOUNT_ACTIVITY"):
                repair.verify_rollback_accounting(backup)

    def test_goal_binding_covers_the_precise_root_plan(self):
        docs = Path(__file__).resolve().parents[1] / "docs"
        plan = (docs / "production/STABLE4_DD30_MONITOR_ONLY_ROOT_PLAN_20261123.json").read_text(encoding="utf-8")
        campaign = json.loads((docs / "implementation/goal-campaigns/8b007d5a-f46c-4752-9f71-70d3967712c0.json").read_bytes())
        self.assertEqual(json.loads(plan)["ddWriterRepair"], repair.PLAN)
        self.assertEqual(campaign["executionPlanSha256"], hashlib.sha256(plan.encode("utf-8")).hexdigest())
        self.assertFalse(campaign["ordersEnabled"])
