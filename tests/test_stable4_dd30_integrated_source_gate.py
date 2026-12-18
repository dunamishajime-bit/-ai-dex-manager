"""STABLE4 DD30 integrated release: source/authority regression, no order IO."""
from __future__ import annotations

import copy
import importlib.util
import json
from pathlib import Path
import unittest

ROOT = Path(__file__).resolve().parents[1]
SCRIPT = ROOT / "scripts/ops/deploy/stable4_dd30_integrated_source_gate.py"
SPEC = importlib.util.spec_from_file_location("integrated_dd30_gate", SCRIPT)
assert SPEC and SPEC.loader
MOD = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(MOD)
MANIFEST = json.loads((
    ROOT / "docs/production/STABLE4_DD30_INTEGRATED_SOURCE_MANIFEST_20261123.json").read_text(encoding="utf8"))


class IntegratedStable4Dd30GuardTests(unittest.TestCase):
    def test_all_critical_sources_and_master_goal_are_verified(self):
        out = MOD.verify(ROOT)
        self.assertEqual(out["integratedFilesVerified"], len(MANIFEST["sourceSha256"]))
        self.assertEqual(out["v4Dd30EntryHold"], "PASS")
        self.assertEqual(out["ownerGoalApprovalCode"], "PRESERVED")
        self.assertFalse(out["productionInstalled"])
        self.assertFalse(out["liveOrderAuthorization"])
        self.assertEqual(out["oldC731Cutover"], "BLOCKED_REQUIRES_NEW_EXACT_SHA_GOAL_PLAN")

    def test_change_in_critical_venue_or_stop_api_rejected(self):
        data = copy.deepcopy(MANIFEST)
        data["sourceSha256"]["lib/v12-v4-runner-engine.ts"] = "0" * 64
        with self.assertRaisesRegex(AssertionError, "INTEGRATED_SOURCE_SHA_MISMATCH"):
            MOD.verify(ROOT, data)

    def test_render_observation_source_cannot_be_omitted(self):
        data = copy.deepcopy(MANIFEST)
        del data["sourceSha256"]["lib/render-independent-six-hour-journal.ts"]
        with self.assertRaisesRegex(AssertionError, "INTEGRATED_SOURCE_LIST_INCOMPLETE"):
            MOD.verify(ROOT, data)

    def test_idle_q102_ownership_and_readonly_audit_must_remain_pinned(self):
        for rel in ("lib/idle-q102-peer-ownership.ts", "scripts/disdex-idle-q102-peer-readonly-audit.ts"):
            with self.subTest(path=rel, case="missing"):
                data = copy.deepcopy(MANIFEST)
                del data["sourceSha256"][rel]
                with self.assertRaisesRegex(AssertionError, "INTEGRATED_SOURCE_LIST_INCOMPLETE"):
                    MOD.verify(ROOT, data)
            with self.subTest(path=rel, case="changed"):
                data = copy.deepcopy(MANIFEST)
                data["sourceSha256"][rel] = "0" * 64
                with self.assertRaisesRegex(AssertionError, "INTEGRATED_SOURCE_SHA_MISMATCH:" + rel):
                    MOD.verify(ROOT, data)

    def test_wrong_dd21_or_dd30_hard_limit_claim_rejected(self):
        for patch in (
            {"v4DdEntryHold": .21},
            {"portfolioDrawdownGuaranteedBelow30": True},
        ):
            data = copy.deepcopy(MANIFEST)
            data.update(patch)
            with self.assertRaisesRegex(AssertionError, "DD30_SCOPE_INVALID"):
                MOD.verify(ROOT, data)

    def test_old_owner_approval_cannot_be_reused(self):
        for patch in (
            {"ownerApprovalVerified": True},
            {"formalCutoverComplete": True},
            {"oldC731FormalCutoverMayBeUsed": True},
        ):
            data = copy.deepcopy(MANIFEST)
            data.update(patch)
            with self.assertRaises(AssertionError):
                MOD.verify(ROOT, data)

    def test_no_order_authority_can_be_claimed_by_source_gate(self):
        data = copy.deepcopy(MANIFEST)
        data["liveOrderAuthority"] = True
        with self.assertRaisesRegex(AssertionError, "UNVERIFIED_LIVE_AUTHORITY_FORBIDDEN"):
            MOD.verify(ROOT, data)


if __name__ == "__main__":
    unittest.main()
