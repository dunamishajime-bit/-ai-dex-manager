import copy
import hashlib
import json
from pathlib import Path
import sys
import unittest
from unittest.mock import patch

deploy = Path(__file__).resolve().parent
sys.path.insert(0, str(deploy))
import disdex_aster_capacity_permits as permits


class CapacityPermitTests(unittest.TestCase):
    def setUp(self):
        self.inputs = (deploy / "stable4-aster-capacity-cutover-inputs-20261208.json").read_bytes()
        self.previous = json.loads((deploy / "stable4-pinned-restart-20261208.json").read_bytes())

    def test_exact_v4_and_five_peers_have_distinct_approval_members(self):
        plan = permits.build_plan(self.inputs, self.previous)
        rows = {row["runner"]: row for row in plan["runners"]}
        deployment = json.loads(self.inputs)["releases"]
        self.assertEqual(set(rows), set(permits.gate.RUNNER_SPECS))
        self.assertEqual(rows["V12_V4"]["sourceSha"], deployment["v4"]["sha"])
        for scope in deployment["peers"]["scopes"]:
            self.assertEqual(rows[scope]["sourceSha"], deployment["peers"]["sha"])
        self.assertNotIn("HYPE_TREND_LONG", rows)
        self.assertEqual(len({row["planSha256"] for row in rows.values()}), 6)

    def test_root_rejects_a_modified_plan_even_with_valid_json(self):
        original = permits.build_plan(self.inputs, self.previous)
        changed = copy.deepcopy(original)
        changed["runners"][0]["sourceSha"] = "f" * 40
        with self.assertRaisesRegex(ValueError, "CAPACITY_PERMIT_PLAN_CONTENT_CHANGED"):
            permits.check_plan(permits.gate.canonical(changed), self.inputs, self.previous)

    def test_active_order_grants_and_missing_replacement_cannot_be_confused(self):
        plan = permits.build_plan(self.inputs, self.previous)
        with patch.object(permits, "authorize", side_effect=ValueError("invalid signature")), \
                patch.object(permits, "publish_preparation") as publish:
            with self.assertRaisesRegex(ValueError, "invalid signature"):
                permits.prepare(permits.gate.canonical(plan), self.inputs, "approval", "1", b"invalid")
        publish.assert_not_called()

    def test_permits_are_bound_to_new_plan_and_do_not_expand_the_prior_lifetime(self):
        plan = permits.build_plan(self.inputs, self.previous)
        plan_sha = hashlib.sha256(permits.gate.canonical(plan)).hexdigest()
        rows = plan["runners"]
        grant = {"id": "fce7ccdd-f0ca-4e69-9a7d-d0fe4fdc97b0", "ordersEnabled": True}
        prior_expiry = {row["runner"]: 2000 for row in rows}
        hold = {"scope": "GLOBAL", "active": True, "action": "HOLD_PROTECTED",
                "operator": permits.gate.HOLD_OPERATOR, "strategyId": permits.gate.HOLD_STRATEGY,
                "reason": permits.gate.HOLD_REASON}
        packet = permits.prepare_permit_documents(plan, plan_sha, grant, hold, prior_expiry, "a" * 64, 1000)
        self.assertEqual(len(packet), 6)
        for row in rows:
            value = json.loads(packet[row["runner"] + ".json"])
            self.assertEqual(value["approvedSha"], row["sourceSha"])
            self.assertEqual(value["bundleActivationPlanSha256"], plan_sha)
            self.assertEqual(value["expiresAt"], 2000)


if __name__ == "__main__":
    unittest.main()
