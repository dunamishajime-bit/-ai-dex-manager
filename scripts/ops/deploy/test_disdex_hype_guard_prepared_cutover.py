import json
import sys
import types
import unittest
from unittest.mock import patch

if sys.platform == "win32":
    sys.modules.setdefault("fcntl", types.SimpleNamespace(LOCK_EX=2, LOCK_SH=1, LOCK_NB=4, LOCK_UN=8))

import disdex_hype_guard_prepared_cutover as hype
import disdex_q102_guard_cutover as cutover

NOW = 1796833180000
V4 = "f" * 40
HOLD = "a" * 64


class HypeGuardPrivatePermitTest(unittest.TestCase):
    def test_unsettled_or_stale_pending_exposure_blocks_cutover(self):
        flat = {"schema": "disdex-pending-exposure/v1", "accountScope": "ASTER_FUTURES",
                "updatedAt": NOW, "entries": [{"status": "RELEASED"}]}
        with patch.object(hype.gate, "read_json", return_value=(flat, b"")):
            hype.verify_flat_pending(NOW)
        for changes in ({"updatedAt": NOW - 900_001}, {"entries": [{"status": "RESERVED"}]},
                        {"entries": [None]}):
            with self.subTest(changes=changes), patch.object(hype.gate, "read_json",
                                                           return_value=({**flat, **changes}, b"")):
                with self.assertRaisesRegex(ValueError, "H48_GUARD_PENDING_EXPOSURE_NOT_PROVED_FLAT"):
                    hype.verify_flat_pending(NOW)

    def documents(self, *, target_gross=1.5, expiry=NOW + 3_600_000):
        plan = hype.gate.canonical({
            "sourceSha": hype.SOURCE, "targetHypeGross": target_gross, "sizingAccount": "ASTER_FUTURES",
            "sizingAsset": "USDT", "holdHours": 48, "stopTriggerPct": 8, "stopReduceOnly": True,
            "stopOrderType": "STOP_MARKET", "residentStopRequired": True,
            "policy": "H48_R4_RESIDENT_STOP8", "killSwitchSha256": HOLD,
        })
        plan_hash = hype.gate.sha256(plan)
        raw = hype.gate.canonical({
            "schema": "disdex-h48-stop8-scoped-order-permit/v2", "approvedSha": hype.SOURCE,
            "planSha256": plan_hash, "killSwitchSha256": HOLD, "approvalId": hype.HYPE_GOAL,
            "scope": hype.SCOPE, "ordersEnabled": True, "expiresAt": expiry,
        })
        digest = hype.gate.sha256(raw)
        receipt = hype.gate.canonical({
            "status": "H48_CAPACITY_PERMIT_PREPARED_WITHOUT_ACTIVATION", "sourceSha": hype.SOURCE,
            "planSha256": plan_hash, "companionV4Sha": V4, "approvalId": hype.HYPE_GOAL, "runId": hype.PREP_RUN,
            "killSwitchSha256": HOLD, "permitSha256": digest, "ordersEnabled": False,
            "orderPermitIssued": False, "ordersSent": 0, "cancelsSent": 0, "positionChangesSent": 0,
            "permitExpiresAt": expiry,
        })
        return plan_hash, digest, [receipt, raw, b"certificate", b"signed receipt", b"public key", plan]

    def verify(self, documents):
        plan_hash, digest, inputs = documents
        with (
            patch.object(hype, "CERT_PLAN", plan_hash),
            patch.object(hype, "PRIVATE_PERMIT", digest),
            patch.object(hype.gate, "trusted_dir"),
            patch.object(hype.Path, "resolve", lambda path: path),
            patch.object(hype, "immutable_bytes", side_effect=inputs),
        ):
            return hype.private_permit(v4=V4, hold=HOLD, now=NOW)

    def test_exact_prepared_permit_preserves_h48_stop8_terms(self):
        documents = self.documents()
        permit, inventory = self.verify(documents)
        self.assertEqual(hype.gate.sha256(permit), documents[1])
        self.assertTrue(json.loads(permit)["ordersEnabled"])
        self.assertEqual(inventory[hype.PERMIT_PATH], documents[1])
        self.assertEqual(len(inventory), 4)

    def test_rejects_changed_gross_and_stale_permit(self):
        with self.assertRaisesRegex(ValueError, "H48_GUARD_CERTIFICATE_TERMS_CHANGED"):
            self.verify(self.documents(target_gross=2))
        with self.assertRaisesRegex(ValueError, "H48_GUARD_PRIVATE_PERMIT_INVALID"):
            self.verify(self.documents(expiry=NOW + 60_000))

    def test_hype_activation_marker_is_the_individually_approved_permit(self):
        rows = []
        for scope in cutover.boot.TAGS:
            source = hype.PREVIOUS if scope == hype.SCOPE else "d" * 40
            unit = "disdex-test-" + scope.lower().replace("_", "-") + f"@{source}.service"
            rows.append({"scope": scope, "sha": source, "unit": unit, "pin": [source, unit], "artifacts": []})
        before = {"schema": "disdex-pinned-boot-restore/v1", "runners": rows, "safety": []}
        old_pins = hype.gate.canonical({"runners": {row["scope"]: {"sha": row["sha"], "serviceUnit": row["unit"]}
                                                   for row in rows}})
        old_runtime = hype.gate.canonical({"schema": "disdex-unified-deployment-plan/v2", "ordersEnabled": False,
                                           "runners": {row["scope"]: row["sha"] for row in rows}})
        current = {cutover.boot.PINS: old_pins, cutover.current_plan.CURRENT_PLAN: old_runtime}
        prior = cutover.source_row(rows, hype.SCOPE)
        target = prior["unit"].replace(hype.PREVIOUS, hype.SOURCE)
        units = {cutover.unit_plan.SYSTEMD / target: b"test unit"}
        artifact_hashes = {path: "c" * 64 for path in cutover.authority.expected_authorities(
            hype.SCOPE, hype.SOURCE, "b" * 64)}
        compiled_plan = {"scope": hype.SCOPE, "sourceSha": hype.SOURCE, "previousSourceSha": hype.PREVIOUS,
                         "currentPlanSha256": hype.gate.sha256(old_runtime)}
        with (
            patch.object(cutover, "coherent_baseline", return_value=(current, before, prior, {})),
            patch.object(hype, "private_permit", return_value=(b"verified permit", artifact_hashes)),
            patch.object(cutover.unit_plan, "render_unit_layout",
                         return_value=({hype.SCOPE: (hype.SOURCE, target)}, units, {})),
        ):
            result = cutover.compile_scope(compiled_plan, "b" * 64, now=NOW, nonce_digest="a" * 64)
        self.assertEqual(result["markerPath"], hype.PERMIT_PATH)
        self.assertEqual(result["marker"], b"verified permit")
        self.assertEqual(result["artifacts"], {})
        self.assertEqual([r for r in result["after"]["runners"] if r["scope"] != hype.SCOPE],
                         [r for r in rows if r["scope"] != hype.SCOPE])

    def test_existing_position_or_pending_blocks_live_transition(self):
        metadata = {"uid": 1000, "gid": 1000}
        base = {"schema": "disdex-h48-native-execution-journal/v1", "sourceSha": hype.PREVIOUS, "mode": "FLAT"}
        for patch_data in ({"position": {"quantity": 1}}, {"pending": {"clientOrderId": "fixture"}},
                           {"reviewReason": "reconciliation-required"}):
            payload = hype.gate.canonical({**base, **patch_data})
            with patch.object(hype, "read_known_file", return_value=(metadata, payload)):
                with self.assertRaisesRegex(ValueError, "H48_GUARD_JOURNAL_NOT_FLAT"):
                    hype.read_flat_journal(hype.PREVIOUS)


if __name__ == "__main__":
    unittest.main()
