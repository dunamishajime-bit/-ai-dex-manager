import copy
import json
from pathlib import Path
import sys
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts/ops/deploy"))
import disdex_v4_xrp_unsent_reconcile as mod


class XRPReconciliationScopeTest(unittest.TestCase):
    def snapshots(self):
        before = {"releaseSha": mod.SOURCE, "revision": 9,
                  "intents": {"xrp": {"legId": "leg", "stage": "UNKNOWN"}, "peer": {"stage": "TERMINAL"}},
                  "protections": {"leg": {"phase": "ENTRY_PREPARED"}},
                  "state": {"legs": {"leg": {"status": "PENDING_ENTRY"}}, "journal": [{"eventId": "old"}]}}
        registry = {"accountScope": "ASTER_FUTURES", "entries": [
            {"reservationId": "xrp", "status": "PENDING", "updatedAt": 1},
            {"reservationId": "peer", "status": "RELEASED", "updatedAt": 1}]}
        after, released = copy.deepcopy((before, registry))
        after["revision"] += 1
        after["intents"]["xrp"]["stage"] = "TERMINAL"
        after["state"]["legs"]["leg"]["status"] = "CANCELLED"
        after["protections"]["leg"]["phase"] = "CLOSED"
        after["state"]["journal"].append({"eventId": "local-presubmit-rejected:xrp"})
        released["entries"][0].update(status="RELEASED",updatedAt=2)
        return (before, registry), (after, released)

    def test_exact_local_entry_and_reservation_can_be_reconciled(self):
        before, after = self.snapshots()
        mod.validate_delta("xrp", tuple(map(json.dumps,before)), tuple(map(json.dumps,after)))

    def test_other_reservations_cannot_be_changed(self):
        before, after = self.snapshots()
        after[1]["entries"][1]["updatedAt"] = 55
        with self.assertRaisesRegex(ValueError,"V4_XRP_RESERVATION_DELTA_INVALID"):
            mod.validate_delta("xrp",tuple(map(json.dumps,before)),tuple(map(json.dumps,after)))

    def test_original_journal_cannot_be_overwritten(self):
        before, after = self.snapshots()
        after[0]["state"]["journal"][0]["eventId"] = "amended"
        with self.assertRaisesRegex(ValueError,"V4_XRP_JOURNAL_DELTA_INVALID"):
            mod.validate_delta("xrp",tuple(map(json.dumps,before)),tuple(map(json.dumps,after)))
