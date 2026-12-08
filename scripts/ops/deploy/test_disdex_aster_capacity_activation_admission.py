import hashlib
import json
from pathlib import Path
import sys
import unittest

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import disdex_aster_capacity_cutover_preflight as capacity
import disdex_aster_capacity_permits as permits

from disdex_aster_capacity_activation_admission import verify_packet, verify_v4_window


class AdmissionTests(unittest.TestCase):
    def test_workflow_uses_the_proven_production_host_key_secret(self):
        workflows = HERE.parents[2] / ".github/workflows"
        trusted = (workflows / "disdex-stable4-v4-scoped-certification.yml").read_text(encoding="utf8")
        admission = (workflows / "disdex-aster-capacity-activation-admission.yml").read_text(encoding="utf8")
        for workflow in (trusted, admission):
            self.assertIn("secrets.DISDEX_VPS_KNOWN_HOSTS", workflow)
            self.assertNotIn("secrets.DISDEX_VPS_SSH_KNOWN_HOSTS", workflow)

    def test_all_sealed_artifacts_must_match_the_receipt(self):
        receipt = {"files": {"permit": hashlib.sha256(b"approved").hexdigest()}}
        verify_packet(receipt["files"], {"permit": b"approved"}, {"permit"}, "V4")
        for files in ({"permit": b"changed"}, {}, {"permit": b"approved", "other": b"extra"}):
            with self.assertRaisesRegex(ValueError, "CAPACITY_PACKET_(CONTENT|FILES)_MISMATCH:V4"):
                verify_packet(receipt["files"], files, {"permit"}, "V4")

    def test_v4_proof_requires_three_fresh_increasing_ticks_and_fresh_signed_read(self):
        now = 1796708400000
        runtime = "a" * 40
        good = [now - 122_000, now - 61_000, now - 1_000]
        evidence = {"sha": runtime, "capturedAt": "2026-12-08T05:39:59.100Z",
                    "ordersEnabled": False, "authorizesTrading": False}
        verify_v4_window(good, evidence, runtime, now)
        for invalid in (good[:2], [good[0], good[1], good[1]], [good[0], good[1], now + 1]):
            with self.assertRaisesRegex(ValueError, "CAPACITY_V4_MONITOR_PROOF_INVALID"):
                verify_v4_window(invalid, evidence, runtime, now)
        with self.assertRaisesRegex(ValueError, "CAPACITY_V4_SIGNED_READ_STALE"):
            verify_v4_window([x + 901_000 for x in good], evidence, runtime, now + 901_000)

    def test_new_bundle_digest_requires_an_explicit_validator_binding(self):
        boot = json.loads((HERE / "stable4-pinned-restart-20261208.json").read_bytes())
        raw = (HERE / "stable4-aster-capacity-cutover-inputs-20261208.json").read_bytes()
        plan = permits.build_plan(raw, boot)
        digest = permits.gate.sha256(permits.gate.canonical(plan))
        row = plan["runners"][0]
        hold = {"active": True, "action": "HOLD_PROTECTED", "scope": "GLOBAL",
                "operator": permits.gate.HOLD_OPERATOR, "strategyId": permits.gate.HOLD_STRATEGY,
                "reason": permits.gate.HOLD_REASON}
        approval = {"id": "11111111-2222-4333-8444-555555555555", "ordersEnabled": True}
        now = 1796708400000
        packets = permits.prepare_permit_documents(plan, digest, approval, hold,
            dict.fromkeys(capacity.boot.TAGS, now + 3_600_000), "a" * 64, now)
        permit = json.loads(packets[row["runner"] + ".json"])
        args = dict(runner=row["runner"], source_sha=row["sourceSha"], plan_sha256=row["planSha256"],
                    scope=row["scope"], operation=row["operation"], approval_id=approval["id"],
                    kill_switch=hold, kill_switch_sha256=plan["globalHoldSha256"], now_ms=now)
        with self.assertRaisesRegex(ValueError, "PERMIT_BUNDLE_PLAN_INVALID"):
            permits.gate.validate_runner_permit(permit, **args)
        self.assertEqual(permits.gate.validate_runner_permit(permit, **args, bundle_plan_sha256=digest), permit)


if __name__ == "__main__":
    unittest.main()
