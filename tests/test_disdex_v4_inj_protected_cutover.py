import copy
import json
from pathlib import Path
import sys
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import MagicMock, patch

import disdex_v4_inj_protected_cutover as subject
import disdex_v4_inj_stop_settlement as settlement


class V4InjProtectedCutoverTest(unittest.TestCase):
    def test_existing_matching_artifacts_are_preserved_and_only_missing_files_added(self):
        with TemporaryDirectory() as parent:
            directory = Path(parent) / "artifacts"
            directory.mkdir()
            existing, new = directory / "existing", directory / "missing"
            existing.write_bytes(b"original")
            metadata = {"uid": 0, "gid": 0, "mode": 0o444, "sha256": subject.gate.sha256(b"original")}
            expected = {existing: b"original", new: b"new"}
            with (patch.object(subject.gate, "trusted_dir"),
                  patch.object(subject, "read_known_file", return_value=(metadata, b"original")),
                  patch.object(subject.gate, "install_exact") as install):
                subject.install_or_verify_artifacts(directory, expected)
                install.assert_called_once_with(new, b"new")
            self.assertEqual(existing.read_bytes(), b"original")

    def test_tampered_or_unexpected_artifact_blocks_before_writing(self):
        with TemporaryDirectory() as parent:
            directory = Path(parent)
            existing, new = directory / "existing", directory / "missing"
            existing.write_bytes(b"tampered")
            expected = {existing: b"original", new: b"new"}
            with (patch.object(subject.gate, "trusted_dir"),
                  patch.object(subject, "read_known_file", return_value=(None, b"tampered")),
                  patch.object(subject.gate, "install_exact") as install):
                with self.assertRaisesRegex(ValueError, "EXISTING_ARTIFACT_CHANGED"):
                    subject.install_or_verify_artifacts(directory, expected)
                (directory / "unrelated").write_bytes(b"keep")
                with self.assertRaisesRegex(ValueError, "ARTIFACT_SET_CHANGED"):
                    subject.install_or_verify_artifacts(directory, expected)
                install.assert_not_called()

    def setUp(self):
        self.position = {
            "legId": "INJUSDT:TIME:LONG:1", "entryPrice": "5.09", "stopPrice": "4.835",
            "stopIdSha256": subject.gate.sha256(b"owned-stop"),
            "venueIdSha256": subject.gate.sha256(b"1234"),
        }
        leg = self.position["legId"]
        self.ledger = {
            "schema": 2, "releaseSha": subject.SOURCE,
            "state": {"legs": {leg: {"id": leg, "qty": 3.5, "status": "OPEN",
                                     "entryNotional": 17.814999999999998,
                                     "candidate": {"symbol": "INJUSDT", "effectiveSide": "LONG"}}}, "foreign": []},
            "protections": {leg: {"phase": "STOP_CONFIRMED", "protectedQty": 3.5, "stopClientOrderId": "owned-stop"}},
            "intents": {"owned-stop": {"action": "STOP", "stage": "ACKNOWLEDGED", "legId": leg,
                                      "clientOrderId": "owned-stop", "venueOrderId": "1234",
                                      "command": {"quantity": 3.5, "price": 4.835000000000001}}},
        }
        self.venue = {
            "positions": [{"symbol": "INJUSDT", "positionSide": "BOTH", "positionAmt": "3.500", "entryPrice": "5.09"}],
            "orders": [{"symbol": "INJUSDT", "clientOrderId": "owned-stop", "orderId": 1234, "side": "SELL",
                        "status": "NEW", "type": "STOP_MARKET", "workingType": "MARK_PRICE", "reduceOnly": True,
                        "closePosition": False, "stopPrice": "4.835000", "origQty": "3.5", "executedQty": "0"}],
        }

    def test_owned_position_and_exact_resident_stop(self):
        subject.verify_owned_stop(self.ledger, self.venue, self.position, exclusive=True)

    def test_post_settlement_requires_exact_terminal_stop_and_flat_inventory(self):
        ledger = copy.deepcopy(self.ledger)
        leg = self.position["legId"]
        ledger["state"]["legs"][leg].update(status="CLOSED", qty=0)
        ledger["protections"][leg].update(phase="CLOSED", protectedQty=0)
        ledger["intents"]["owned-stop"]["stage"] = "TERMINAL"
        ledger["state"]["journal"] = [
            {"type": "EXIT_REQUEST", "id": leg, "eventId": "venue-protection-close:owned-stop"},
            {"type": "EXIT_FILL", "id": leg, "eventId": "venue-exit:INJUSDT:42", "qty": 3.5},
        ]
        flat = {"positions": [], "orders": []}
        subject.verify_settled_stop(ledger, flat, self.position)
        for collection in ("positions", "orders"):
            with self.subTest(collection=collection), self.assertRaisesRegex(ValueError, "SETTLED_LEDGER_OR_INVENTORY"):
                subject.verify_settled_stop(ledger, {**flat, collection: self.venue[collection]}, self.position)
        ledger["intents"]["owned-stop"]["venueOrderId"] = "1235"
        with self.assertRaisesRegex(ValueError, "SETTLED_LEDGER_OR_INVENTORY"):
            subject.verify_settled_stop(ledger, flat, self.position)

    def test_settlement_witness_requires_same_control_bound_proof_on_apply(self):
        original, digest, current = "a" * 64, "b" * 64, "c" * 64
        lease = MagicMock(spec=["assert_held"])
        spec = {"beforeSha256": original}
        response = {"beforeSha256": original, "evidenceSha256": digest, "ledgerSha256": original,
                    "observedAt": 1000, "revision": 5}
        with patch.object(settlement.gate, "wait_for_aster_rate_budget_quiet"), \
                patch.object(settlement.boot, "now", return_value=1001), \
                patch.object(settlement.subprocess, "run") as run:
            run.return_value = MagicMock(returncode=0, stdout=json.dumps(response))
            self.assertEqual(settlement.witness(Path("/release"), subject.SOURCE, Path("/state"), spec, lease), response)
            self.assertEqual(lease.assert_held.call_count, 2)
            self.assertIn("preview", run.call_args.args[0])
            with self.assertRaisesRegex(ValueError, "STOP_WITNESS_INVALID"):
                settlement.witness(Path("/release"), subject.SOURCE, Path("/state"), spec, lease, evidence=digest)
            response.update(ledgerSha256=current, revision=6)
            run.return_value.stdout = json.dumps(response)
            self.assertEqual(settlement.witness(Path("/release"), subject.SOURCE, Path("/state"), spec, lease, evidence=digest),
                             response)
            with self.assertRaisesRegex(ValueError, "STOP_WITNESS_INVALID"):
                settlement.witness(Path("/release"), subject.SOURCE, Path("/state"), spec, lease, evidence="d" * 64)

    def test_resume_checks_pinned_committed_digest_and_never_selects_apply(self):
        original, digest, current = "a" * 64, "b" * 64, "c" * 64
        lease = MagicMock(spec=["assert_held"])
        spec = {"beforeSha256": original, "committedLedgerSha256": current}
        response = {"beforeSha256": original, "evidenceSha256": digest, "ledgerSha256": current,
                    "observedAt": 1000, "revision": 6}
        with patch.object(settlement.gate, "wait_for_aster_rate_budget_quiet"), \
                patch.object(settlement.boot, "now", return_value=1001), \
                patch.object(settlement.subprocess, "run") as run:
            run.return_value = MagicMock(returncode=0, stdout=json.dumps(response))
            self.assertEqual(
                settlement.witness(Path("/release"), subject.SOURCE, Path("/state"), spec, lease,
                                   evidence=digest, archive=b"archived prior state"), response)
            self.assertIn("resume", run.call_args.args[0])
            self.assertNotIn("apply", run.call_args.args[0])
            self.assertEqual(run.call_args.kwargs["input"], "archived prior state")
            self.assertNotIn("archived prior state", run.call_args.args[0])
            response["ledgerSha256"] = "d" * 64
            run.return_value.stdout = json.dumps(response)
            with self.assertRaisesRegex(ValueError, "STOP_WITNESS_INVALID"):
                settlement.witness(Path("/release"), subject.SOURCE, Path("/state"), spec, lease,
                                   evidence=digest, archive=b"archived prior state")

    def test_refresh_lease_must_cover_stop_and_refresh_before_cutover(self):
        now = 1_000_000
        hold = "a" * 64
        lease = {"schema": "disdex-v4-evidence-refresh-lease/v2", "scope": "V4_EVIDENCE_REFRESH_ONLY",
                 "approvedSha": subject.SOURCE, "approvedRunner": subject.SCOPE, "ordersEnabled": False,
                 "approvedRunners": [subject.SCOPE], "approvedShaByRunner": {subject.SCOPE: subject.SOURCE},
                 "route": "GITHUB_ACTIONS",
                 "signatureVerified": True, "authorizationMethod": "OWNER_SIGNED_TOKEN",
                 "scopedHold": {"killSwitchSha256": hold}, "approvedAt": 900, "expiresAt": 1250}
        with patch.object(subject, "read_known_file", side_effect=lambda *args: (
            {"gid": 0, "mode": 0o600}, json.dumps(lease).encode()
        )):
            subject.require_refresh_lease(hold, now)
            with self.assertRaisesRegex(ValueError, "V4_INJ_EVIDENCE_LEASE_IDENTITY_MISMATCH"):
                subject.require_refresh_lease("b" * 64, now)
            lease["expiresAt"] = 1200
            with self.assertRaisesRegex(ValueError, "V4_INJ_EVIDENCE_LEASE_EXPIRED_OR_TOO_CLOSE"):
                subject.require_refresh_lease(hold, now)
            lease["expiresAt"] = 999
            with self.assertRaisesRegex(ValueError, "V4_INJ_EVIDENCE_LEASE_EXPIRED_OR_TOO_CLOSE"):
                subject.require_refresh_lease(hold, now)

    def test_reissue_binding_preserves_scope_and_respects_existing_certificate(self):
        prior = {"ordersEnabled": False, "approvedSha": subject.SOURCE, "approvedAt": 100, "expiresAt": 990,
                 "approvalNonceDigest": "a" * 64, "scopedHold": {"killSwitchSha256": "b" * 64}}
        token = {"ordersEnabled": False, "nonce": "fresh", "issuedAt": 999, "expiresAt": 1199}
        replacement = subject.reissued_lease(prior, token, "c" * 64, 1_000_000, 1400)
        self.assertEqual(replacement["expiresAt"], 1400)
        for key in ("approvedSha", "ordersEnabled", "scopedHold"):
            self.assertEqual(replacement[key], prior[key])
        self.assertEqual(replacement["planSha256"], "c" * 64)
        self.assertEqual(replacement["leaseId"], subject.gate.sha256(b"fresh")[:32])
        for original, claim, cap, reason in [
            ({**prior, "expiresAt": 1001}, token, 1400, "REQUIRES_EXPIRED_LEASE"),
            (prior, {**token, "ordersEnabled": True}, 1400, "ORDER_AUTHORITY"),
            ({**prior, "approvalNonceDigest": subject.gate.sha256(b"fresh")}, token, 1400, "NONCE_REUSED"),
            (prior, token, 1200, "CERTIFICATE_WINDOW"),
        ]:
            with self.subTest(reason=reason), self.assertRaisesRegex(ValueError, reason):
                subject.reissued_lease(original, claim, "c" * 64, 1_000_000, cap)

    def test_reissue_rechecks_existing_stop_after_claim_and_before_lease_write(self):
        plan = {"baseSha256": {}, "preservedSha256": {}}
        lease = MagicMock(spec_set=["release", "assert_held", "__enter__", "__exit__"])
        lease.__enter__.return_value = lease
        state = {"ActiveState": "failed", "SubState": "failed", "MainPID": "0", "NRestarts": "0",
                 "WorkingDirectory": str(subject.RELEASE)}
        with (patch.object(subject.boot, "load_plan", return_value={}),
              patch.object(subject.boot, "verify_shared"),
              patch.object(subject, "scopes", return_value=(state, {})),
              patch.object(subject, "quiescent", return_value=True),
              patch.object(subject, "verify_stopped_predecessor"),
              patch.object(subject, "verify_runtime_permit"),
              patch.object(subject, "read_reissue_predecessor", return_value=(object(), {}, 1400, "pending-hash")),
              patch.object(subject, "account_lease", return_value=lease),
              patch.object(subject, "verify_inventory", side_effect=[("ledger", 1000), ValueError("V4_INJ_VENUE_STOP_CHANGED")]),
              patch.object(subject, "emit"), patch.object(subject, "read_token", return_value="token"),
              patch.object(subject, "authorize") as authorize,
              patch.object(subject, "restore_one") as write,
              patch.object(subject, "service") as service):
            with self.assertRaisesRegex(ValueError, "V4_INJ_VENUE_STOP_CHANGED"):
                subject.reissue_evidence(plan, b"plan", "candidate", "10", "20", "campaign")
            authorize.assert_called_once_with("token", "candidate", "10", "20", "campaign",
                                              subject.gate.sha256(b"plan"), consume=True, orders_enabled=False)
            write.assert_not_called()
            service.assert_not_called()
            lease.release.assert_called_once()

    def test_no_order_reissue_requires_the_exact_released_reservations_without_claiming_freshness(self):
        pending = {"schema": "disdex-pending-exposure/v1", "accountScope": "ASTER_FUTURES",
                   "updatedAt": 1_000, "entries": [{"reservationId": "known", "status": "RELEASED"}]}
        checksum = subject.gate.sha256(subject.gate.canonical({
            key: pending[key] for key in ("schema", "accountScope", "entries")
        }))
        subject.require_reissue_reservation_snapshot(pending, checksum, 5_000_000)
        self.assertEqual(pending["updatedAt"], 1_000)
        for edits, reason in [
            ({"updatedAt": 5_000_001}, "PENDING_EXPOSURE"),
            ({"entries": [{"reservationId": "known", "status": "PENDING"}]}, "PENDING_EXPOSURE"),
            ({"entries": [{"reservationId": "other", "status": "RELEASED"}]}, "RESERVATIONS_CHANGED"),
        ]:
            with self.subTest(reason=reason), self.assertRaisesRegex(ValueError, reason):
                subject.require_reissue_reservation_snapshot({**pending, **edits}, checksum, 5_000_000)

    def test_refresh_timestamp_must_come_from_a_recent_signed_observation(self):
        registry = {"schema": "disdex-pending-exposure/v1", "accountScope": "ASTER_FUTURES",
                    "updatedAt": 1000, "entries": [{"reservationId": "known", "status": "RELEASED"}]}
        replacement = subject.refreshed_reservations(registry, 20_000, 21_000)
        self.assertEqual(json.loads(replacement), {**registry, "updatedAt": 20_000})
        for signed_time in (1000, 50_001, 19_999):
            with self.subTest(signed_time=signed_time), self.assertRaisesRegex(ValueError, "SIGNED_OBSERVATION_STALE"):
                subject.refreshed_reservations(registry, signed_time, 50_000)

    def test_stopped_pending_refresh_writes_only_after_two_matching_signed_snapshots(self):
        plan = {"baseSha256": {}, "preservedSha256": {}, "patchSourceSha": "d"*40, "holdSha256": "a"*64}
        registry = {"schema": "disdex-pending-exposure/v1", "accountScope": "ASTER_FUTURES",
                    "updatedAt": 1000, "entries": [{"reservationId": "known", "status": "RELEASED"}]}
        prior = subject.gate.canonical(registry)
        meta = {"uid": 1000, "gid": 1000, "mode": 0o600, "sha256": subject.gate.sha256(prior)}
        replacement = subject.refreshed_reservations(registry, 9000, 9550)
        after = {**meta, "sha256": subject.gate.sha256(replacement)}
        lease = MagicMock(spec_set=["release", "assert_held", "__enter__", "__exit__"])
        lease.__enter__.return_value = lease
        state = {"ActiveState": "failed", "SubState": "failed", "MainPID": "0", "NRestarts": "0",
                 "WorkingDirectory": str(subject.RELEASE)}
        with (patch.object(subject.boot, "load_plan", return_value={}),
              patch.object(subject.boot, "verify_shared"),
              patch.object(subject.boot, "now", return_value=9550),
              patch.object(subject, "scopes", return_value=(state, {})),
              patch.object(subject, "quiescent", return_value=True),
              patch.object(subject, "verify_stopped_predecessor"),
              patch.object(subject, "verify_runtime_permit"),
              patch.object(subject.gate, "_wait_for_live_dd_observer"),
              patch.object(subject, "protected_pending_baseline", return_value=(meta, prior, registry)),
              patch.object(subject, "account_lease", return_value=lease),
              patch.object(subject, "verify_inventory", side_effect=[("ledger", 8000), ("ledger", 9000)]) as inventory,
              patch.object(subject, "emit") as emit, patch.object(subject, "read_token", return_value="token"),
              patch.object(subject, "authorize") as authorize,
              patch.object(subject, "OPS", MagicMock()),
              patch.object(subject, "capture_known_files"),
              patch.object(subject, "read_known_file", side_effect=[(meta, prior), (after, replacement)]),
              patch.object(subject, "restore_one") as write,
              patch.object(subject, "service") as service):
            subject.refresh_protected_pending(plan, b"plan", "candidate", "10", "20", "campaign")
            self.assertEqual(inventory.call_count, 2)
            authorize.assert_called_once_with("token", "candidate", "10", "20", "campaign",
                                              subject.gate.sha256(b"plan"), consume=True, orders_enabled=False)
            write.assert_called_once_with(subject.PENDING_EXPOSURE, replacement, after)
            self.assertEqual(emit.call_args.args, (subject.PENDING_REFRESHED,))
            self.assertFalse(emit.call_args.kwargs["ordersEnabled"])
            service.assert_not_called()
            lease.release.assert_called_once()

    def test_stopped_predecessor_requires_exact_read_only_mount_sources(self):
        name = "lib/v12-v4-hype-native-peer.ts"
        target = subject.RELEASE / name
        pinned = "/etc/disdex/approved/v12-v4-hype-native-peer.ts.src"
        checksum = "a" * 64
        config = {"runners": [{"scope": subject.SCOPE, "artifacts": [[pinned, checksum]]}]}
        mount = f"{pinned}:{target.as_posix()}:rbind"
        with patch.object(subject, "read_known_file", return_value=(
            {"mode": 0o444, "sha256": checksum}, b""
        )) as read:
            with patch.object(subject.boot, "sysctl", side_effect=["", mount]):
                subject.verify_stopped_predecessor(config, {name: checksum})
            self.assertEqual(read.call_args.args[0].as_posix(), pinned)
            for mounts in ([mount, ""], ["", f"{mount} {mount}"],
                           ["", mount.replace("/approved/", "/unapproved/")],
                           ["", f"/etc/disdex/approved:{target.parent.as_posix()}:rbind"]):
                with self.subTest(mounts=mounts), patch.object(subject.boot, "sysctl", side_effect=mounts):
                    with self.assertRaisesRegex(ValueError, "V4_INJ_PREDECESSOR_"):
                        subject.verify_stopped_predecessor(config, {name: checksum})

    def test_hard_block_for_stop_replacement_missing_quantity_or_trigger(self):
        for alteration in ({"clientOrderId": "replacement"}, {"orderId": 1235}, {"reduceOnly": False},
                           {"executedQty": "0.1"}, {"stopPrice": "4.83"}, {"workingType": "CONTRACT_PRICE"}):
            with self.subTest(alteration=alteration):
                venue = copy.deepcopy(self.venue)
                venue["orders"][0].update(alteration)
                with self.assertRaisesRegex(ValueError, "V4_INJ_VENUE_STOP_CHANGED"):
                    subject.verify_owned_stop(self.ledger, venue, self.position, exclusive=False)

    def test_preflight_and_rollback_require_exclusive_initial_inventory(self):
        self.venue["positions"].append({"symbol": "LTCUSDT"})
        subject.verify_owned_stop(self.ledger, self.venue, self.position, exclusive=False)
        with self.assertRaisesRegex(ValueError, "V4_INJ_UNEXPECTED_EXPOSURE"):
            subject.verify_owned_stop(self.ledger, self.venue, self.position, exclusive=True)

    def test_boot_binds_only_two_modules_and_keeps_existing_entries(self):
        config = {"runners": [{"scope": subject.SCOPE, "artifacts": [["existing", "hash"]]},
                             {"scope": "HYPE_TREND_LONG", "artifacts": []}]}
        payload = {name: name.encode() for name in subject.FILES}
        dropin, files = subject.render(config, payload, Path("/etc/disdex/fixed"))
        self.assertEqual(dropin.count(b"BindReadOnlyPaths="), 2)
        self.assertIn(b"sha256sum --strict --check", dropin)
        self.assertNotIn(b"Environment=", dropin)
        self.assertEqual(len(files), 3)
        self.assertEqual(config["runners"][0]["artifacts"][0], ["existing", "hash"])
        self.assertEqual(config["runners"][1]["artifacts"], [])
        self.assertEqual(config["runners"][0]["artifacts"][-1], [str(subject.DROPIN), subject.gate.sha256(dropin)])

    def test_preflight_refuses_to_continue_after_trade_book_changes(self):
        lease = MagicMock(spec_set=["assert_held", "release"])
        first = {"sha256": "before"}
        second = {"sha256": "after"}
        with patch.object(subject, "read_known_file", side_effect=[(first, json.dumps(self.ledger)), (second, b"{}")]), \
             patch.object(subject, "read_inventory", return_value=self.venue):
            with self.assertRaisesRegex(ValueError, "V4_INJ_LEDGER_CHANGED_DURING_SIGNED_READ"):
                subject.verify_inventory({"position": self.position}, lease, exclusive=True)

    def test_controller_plan_binds_every_executor(self):
        docs = Path("docs/implementation/v4-inj-protected-cutover")
        plan = json.loads((docs / "plan.json").read_bytes())
        self.assertEqual(set(plan["filesSha256"]), set(subject.FILES))
        for name, digest in plan["executorsSha256"].items():
            source = (Path("scripts/ops/deploy") / name).read_bytes()
            if sys.platform == "win32":
                source = source.replace(b"\r\n", b"\n")
            self.assertEqual(subject.gate.sha256(source), digest)

    def test_collector_change_is_scoped_and_exact(self):
        original = b"before\n" + subject.REFRESH_OLD_CHECK + b"\nafter"
        fixed = subject.fixed_collector(original)
        self.assertEqual(fixed, b"before\n" + subject.REFRESH_SCOPED_CHECK + b"\nafter")
        self.assertIn(b"input.scopedHold !== undefined", fixed)
        for candidate in (fixed, original + original):
            with self.assertRaisesRegex(ValueError, "V4_INJ_COLLECTOR_SOURCE_CHANGED"):
                subject.fixed_collector(candidate)

    def test_rejected_signed_inventory_never_stops_v4_or_mutates_authority(self):
        lease = MagicMock(spec_set=["assert_held", "release", "__enter__", "__exit__"])
        lease.__enter__.return_value = lease
        cfg = {"runners": [{"scope": subject.SCOPE, "artifacts": []}]}
        state = {"MainPID": "142459", "ActiveState": "active", "SubState": "running", "NRestarts": "0"}
        plan = {"baseSha256": {}, "preservedSha256": {}, "holdSha256": "a" * 64}
        payload = {name: b"reviewed" for name in subject.FILES}
        with patch.object(subject.boot, "load_plan", return_value=cfg), \
             patch.object(subject.boot, "verify_shared"), \
             patch.object(subject.boot, "run_state", return_value=state), \
             patch.object(subject.boot, "sysctl", return_value="active"), \
             patch.object(subject, "require_refresh_lease"), \
             patch.object(subject, "require_fresh_pending"), \
             patch.object(subject, "verify_runtime_permit"), \
             patch.object(subject, "prepare_refresh", return_value=(b"refresh", {})), \
             patch.object(subject.gate, "_wait_for_live_dd_observer"), \
             patch.object(subject, "scopes", return_value=(state, {})), \
             patch.object(subject, "verified_mount"), \
             patch.object(subject, "account_lease", return_value=lease), \
             patch.object(subject, "verify_inventory", side_effect=ValueError("V4_INJ_VENUE_STOP_CHANGED")), \
             patch.object(subject, "service") as service, \
             patch.object(subject, "authorize") as authorize:
            with self.assertRaisesRegex(ValueError, "V4_INJ_VENUE_STOP_CHANGED"):
                subject.execute(plan, b"plan", "candidate", "10", "20", "campaign", payload, {})
            service.assert_not_called()
            authorize.assert_not_called()
            lease.release.assert_called_once()


if __name__ == "__main__":
    unittest.main()
