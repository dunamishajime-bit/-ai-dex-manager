import copy
import json
from pathlib import Path
import sys
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts/ops/deploy"))
import disdex_v4_bnb_unsent_reconcile as mod


class BNBReconciliationScopeTest(unittest.TestCase):
    def snapshots(self):
        before = {"releaseSha": mod.SOURCE, "revision": 9,
                  "intents": {"bnb": {"legId": "leg", "stage": "ACKNOWLEDGED"}, "peer": {"stage": "TERMINAL"}},
                  "protections": {"leg": {"phase": "ENTRY_PREPARED"}},
                  "state": {"legs": {"leg": {"status": "PENDING_ENTRY"}}, "journal": [{"eventId": "old"}]}}
        registry = {"accountScope": "ASTER_FUTURES", "entries": [
            {"reservationId": "bnb", "status": "PENDING", "updatedAt": 1},
            {"reservationId": "peer", "status": "RELEASED", "updatedAt": 1}]}
        after, released = copy.deepcopy((before, registry))
        after["revision"] += 1
        after["intents"]["bnb"]["stage"] = "TERMINAL"
        after["state"]["legs"]["leg"]["status"] = "CANCELLED"
        after["protections"]["leg"]["phase"] = "CLOSED"
        after["state"]["journal"].append({"eventId": "local-presubmit-rejected:bnb"})
        released["entries"][0].update(status="RELEASED",updatedAt=2)
        return (before, registry), (after, released)

    def test_systemd_represents_the_exact_readonly_budget_bind_with_rbind(self):
        mount = f"{mod.RELEASE.as_posix()}/deploy/v4-staged-overlay/files/lib/disdex-aster-global-rate-budget.ts.src:{mod.RELEASE.as_posix()}/lib/disdex-aster-global-rate-budget.ts"
        self.assertTrue(mod.bound_budget_source(f"/other:/other:rbind {mount}:rbind"))
        self.assertFalse(mod.bound_budget_source(f"{mount}:unsupported"))
        self.assertFalse(mod.bound_budget_source(f"{mount}:rbind /unexpected:{mod.RELEASE.as_posix()}/lib/disdex-aster-global-rate-budget.ts:rbind"))

    def test_exact_local_entry_and_reservation_can_be_reconciled(self):
        before, after = self.snapshots()
        mod.validate_delta("bnb", tuple(map(json.dumps,before)), tuple(map(json.dumps,after)))

    def test_other_reservations_cannot_be_changed(self):
        before, after = self.snapshots()
        after[1]["entries"][1]["updatedAt"] = 55
        with self.assertRaisesRegex(ValueError,"V4_BNB_RESERVATION_DELTA_INVALID"):
            mod.validate_delta("bnb",tuple(map(json.dumps,before)),tuple(map(json.dumps,after)))

    def test_original_journal_cannot_be_overwritten(self):
        before, after = self.snapshots()
        after[0]["state"]["journal"][0]["eventId"] = "amended"
        with self.assertRaisesRegex(ValueError,"V4_BNB_JOURNAL_DELTA_INVALID"):
            mod.validate_delta("bnb",tuple(map(json.dumps,before)),tuple(map(json.dumps,after)))

    def test_exact_unreconciled_writer_history_proves_the_local_gate(self):
        unit = '''Environment="DISDEX_STABLE4_DD_PREORDER_REQUIRED=true" "DISDEX_STABLE4_DD_RUNNER=V4" "DISDEX_STABLE4_DD_STATE_PATH=/var/lib/disdex/shared/stable4-live/dd-ledger.json"'''
        failed = {"status": "UNRECONCILED", "event": "STABLE4_LIVE_DD_RECONCILIATION_FAILED"}
        history = "\n".join(json.dumps(x) for x in (failed, failed))
        with patch.object(mod.boot, "sysctl", return_value=unit), patch.object(mod.subprocess, "check_output", return_value=history):
            mod.prove_local_dd_hold()
        with patch.object(mod.boot, "sysctl", return_value=unit), patch.object(mod.subprocess, "check_output", return_value=history+'\n{"status":"RECONCILED"}'):
            with self.assertRaisesRegex(ValueError, "V4_BNB_HISTORICAL_DD_HOLD_NOT_PROVEN"):
                mod.prove_local_dd_hold()
        with patch.object(mod.boot, "sysctl", return_value=unit.replace("=true","=false")):
            with self.assertRaisesRegex(ValueError, "V4_BNB_LIVE_DD_CONTRACT_CHANGED"):
                mod.prove_local_dd_hold()
