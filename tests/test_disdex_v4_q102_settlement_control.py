
"""Review-only synthetic cases for the exact V4 peer-settlement control."""
import json
from pathlib import Path, PurePosixPath
import shlex
import sys
import tempfile
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts/ops/deploy"))
import disdex_v4_budget_repair_live as mod


class ExactV4PeerSettlementControl(unittest.TestCase):
    def setUp(self):
        self.plan = {
            "previousSourceSha": mod.V4_DD_REJECTION_REPAIR,
            "sourceSha": mod.V4_Q102_CONFIRMED_STOP_WAIT,
            "bundlePlanSha256": "a" * 64,
            "childPlanSha256": "b" * 64,
            "issuancePlanSha256": "c" * 64,
            "issuanceControlSha": "d" * 40,
        }
        self.target = mod.transition_from_plan(self.plan, active=True)

    def test_reject_other_pairs_and_missing_root_plan(self):
        self.assertTrue(self.target.active_predecessor)
        unknown = "9" * 40
        for edits in (
            {"sourceSha": unknown}, {"previousSourceSha": unknown},
            {"sourceSha": self.target.predecessor, "previousSourceSha": self.target.source},
            {"previousSourceSha": mod.V4_GUARD_RECOVERY}, {"childPlanSha256": ""},
        ):
            with self.assertRaisesRegex(ValueError, "V4_ACTIVE_TRANSITION_INVALID"):
                mod.transition_from_plan({**self.plan, **edits}, active=True)
        self.assertNotEqual(mod.transition_from_plan(self.plan, active=False).source, self.target.source)

    def test_renders_canonical_guard_in_staged_runtime_and_checks_effective_env(self):
        places = {name: Path("/fixture") / name for name in ("dropin_dir", "overlay_source", "common", "env")}
        with (
            patch.object(mod, "read_broker_template", return_value=b"synthetic-broker"),
            patch.object(mod.gate, "RELEASE_ROOT", PurePosixPath("/home/deploy/disdex-trading/releases")),
        ):
            rows = mod.read_configs({"artifacts": []}, places, self.target)
        exec_start = next(line for line in rows[places["dropin_dir"] / mod.FINAL].decode().splitlines()
                          if line.startswith("ExecStart=/bin/sh -ec "))
        exports = shlex.split(shlex.split(exec_start.removeprefix("ExecStart="))[2].split(";", 1)[0])[1:]
        for name, value in mod.gate.V4_MARGIN_GUARD_ENV.items():
            self.assertEqual([x for x in exports if x.startswith(name + "=")], [f"{name}={value}"])
        env = [f"{key}={value}".encode() for key, value in mod.gate.V4_MARGIN_GUARD_ENV.items()]
        self.assertTrue(env)
        mod.verify_canonical_v4_margin_guard_env(self.target.source, env)
        for corrupted in (env[1:], env + env[:1], [env[0].split(b"=", 1)[0] + b"=invalid", *env[1:]]):
            with self.assertRaisesRegex(ValueError, "V4_REPAIR_EFFECTIVE_MARGIN_GUARD_MISMATCH"):
                mod.verify_canonical_v4_margin_guard_env(self.target.source, corrupted)

    def test_only_reviewed_hype_engine_and_exact_refresh_target_change(self):
        digest = "e" * 64
        self.assertEqual(mod.expected_hype_companion_digest(self.target, "lib/v12-v4-runner-engine.ts", digest),
                         "a54232a2764d454cb623ee8727bfa57a3671af3d8208ef5a28cc7b5120a33879")
        self.assertEqual(mod.expected_hype_companion_digest(self.target, "lib/v12-v4-hype-native-peer.ts", digest), digest)
        self.assertEqual(mod.v4_public_paths(self.target.source)["refreshLease"].name, self.target.source + ".json")
        self.assertIn(self.target.source, mod.refresh.CAPACITY_V4_RELEASES)
        with self.assertRaisesRegex(ValueError, "CAPACITY_V4_AUTHORITY_SOURCE_INVALID"):
            mod.v4_public_paths("9" * 40)

    def test_reviewed_held_q102_build_recovers_only_the_stopped_dd_predecessor(self):
        target = mod.transition_from_plan({**self.plan, "sourceSha": mod.V4_Q102_HELD_FRESHNESS}, active=True)
        self.assertFalse(target.active_predecessor)
        self.assertEqual(target.predecessor, mod.V4_DD_REJECTION_REPAIR)
        previous = "e" * 64
        self.assertEqual(mod.expected_hype_companion_digest(target, "lib/v12-v4-runner-engine.ts", previous),
                         "0151d15ad82d02bc36ba3731c80ab26d082ae85238603bbe87ad988539d6defb")
        self.assertEqual(mod.expected_hype_companion_digest(target, "lib/v12-v4-peer-state-owners.ts", previous),
                         "6a9439031f60fc23059f8682a7128c1d3a959ccf074c886d5b1653a28801d2bf")
        self.assertEqual(mod.expected_hype_companion_digest(target, "lib/v12-v4-hype-native-peer.ts", previous), previous)
        self.assertTrue(mod.uses_canonical_v4_margin_guard(target.source))
        self.assertIn(target.source, mod.refresh.CAPACITY_V4_RELEASES)
        self.assertEqual(mod.v4_public_paths(target.source)["time37"].name, target.source + ".json")

    def test_quote_repair_uses_the_exact_stopped_pair_and_reviewed_engine(self):
        plan = {**self.plan, "previousSourceSha": mod.V4_Q102_HELD_FRESHNESS, "sourceSha": mod.V4_Q102_QUOTE_WAIT}
        transition = mod.transition_from_plan(plan, active=True)
        self.assertFalse(transition.active_predecessor)
        self.assertTrue(mod.uses_canonical_v4_margin_guard(transition.source))
        self.assertEqual(mod.expected_hype_companion_digest(transition, "lib/v12-v4-runner-engine.ts", "a" * 64),
                         mod.QUOTE_WAIT_ENGINE_DIGEST)
        self.assertIn(transition.source, mod.refresh.CAPACITY_V4_RELEASES)
        with self.assertRaisesRegex(ValueError, "V4_ACTIVE_TRANSITION_INVALID"):
            mod.transition_from_plan({**plan, "previousSourceSha": mod.V4_DD_REJECTION_REPAIR}, active=True)

    def test_h48_receipt_retry_preserves_the_active_predecessor_and_unrelated_companion_bytes(self):
        plan = {**self.plan, "previousSourceSha": mod.V4_Q102_QUOTE_WAIT, "sourceSha": mod.V4_H48_CERTIFICATE_RETRY}
        transition = mod.transition_from_plan(plan, active=True)
        self.assertTrue(transition.active_predecessor)
        self.assertTrue(mod.uses_canonical_v4_margin_guard(transition.source))
        self.assertIn(transition.source, mod.refresh.CAPACITY_V4_RELEASES)
        for path in mod.HYPE_PEER_FILES:
            expected = mod.H48_CERTIFICATE_RETRY_DIGEST if path == "lib/v12-v4-hype-native-peer.ts" else "a" * 64
            self.assertEqual(mod.expected_hype_companion_digest(transition, path, "a" * 64), expected)
        with self.assertRaisesRegex(ValueError, "V4_ACTIVE_TRANSITION_INVALID"):
            mod.transition_from_plan({**plan, "previousSourceSha": mod.V4_Q102_HELD_FRESHNESS}, active=True)

    def test_existing_refresh_retry_is_reused_only_if_both_root_files_match(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            retry, sums = root / "retry.py", root / "sha256sums"
            expected = {retry: b"retry program", sums: b"checksums"}
            self.assertEqual(mod.refresh_retry_files_to_install(expected), expected)
            retry.write_bytes(expected[retry])
            trusted = {"uid": 0, "gid": 0, "mode": 0o444}

            def read_known(path, uid):
                return (trusted, path.read_bytes()) if path.is_file() else (None, None)

            with patch.object(mod.gate, "trusted_dir"), patch.object(mod, "read_known_file", side_effect=read_known):
                with self.assertRaisesRegex(ValueError, "V4_REPAIR_EXISTING_REFRESH_RETRY_MISMATCH"):
                    mod.refresh_retry_files_to_install(expected)
                sums.write_bytes(expected[sums])
                self.assertEqual(mod.refresh_retry_files_to_install(expected), {})
                retry.write_bytes(b"changed program")
                with self.assertRaisesRegex(ValueError, "V4_REPAIR_EXISTING_REFRESH_RETRY_MISMATCH"):
                    mod.refresh_retry_files_to_install(expected)

    def test_quote_outage_accepts_only_the_unchanged_ledger_and_fresh_reconciled_q102(self):
        raw = b"synthetic stopped ledger"
        mark = [{"owner": "Q102", "symbol": "AVAXUSDT", "side": "SHORT", "qty": 11}]
        now = mod.AVAX_SIGNED_CLOSE_AT + 600_000
        state = {"version": 1, "mode": "LIVE", "runtimeCommitSha": mod.Q102_SETTLED_STATE_SOURCE,
                 "lastReconciledAt": now - 60_000}
        with patch.object(mod, "QUOTE_STOPPED_LEDGER_DIGEST", mod.gate.sha256(raw)), patch.object(mod.gate, "_now_ms", return_value=now):
            with patch.object(mod, "read_known_file", return_value=({"uid": 1000}, json.dumps(state).encode())):
                self.assertTrue(mod.verified_quote_outage_mark(mark, raw))
                self.assertFalse(mod.verified_quote_outage_mark(mark, b"edited"))
                self.assertFalse(mod.verified_quote_outage_mark([{**mark[0], "qty": 10}], raw))
            for update in ({"position": {"quantity": 1}}, {"pending": {"symbol": "AVAXUSDT"}},
                           {"lastReconciledAt": mod.AVAX_SIGNED_CLOSE_AT - 1}, {"lastReconciledAt": now + 1}):
                with patch.object(mod, "read_known_file", return_value=({"uid": 1000}, json.dumps({**state, **update}).encode())):
                    self.assertFalse(mod.verified_quote_outage_mark(mark, raw))

    def test_gross_readback_waits_until_the_same_pid_executes_v4(self):
        unit, release = self.target.unit, self.target.release
        state = {"ActiveState": "active", "SubState": "running", "MainPID": "456",
                 "NRestarts": "0", "WorkingDirectory": str(release)}
        shell = b"/bin/sh\0-ec\0export DISDEX_TOTAL_GROSS=4.25; exec node scripts/v12-v4-production-runner.ts\0"
        node = b"/usr/bin/node\0node_modules/.bin/tsx\0scripts/v12-v4-production-runner.ts\0--daemon\0"
        with (
            patch.object(mod.boot, "run_state", return_value=state),
            patch.object(mod.Path, "read_bytes", side_effect=[shell, node]),
            patch.object(mod.Path, "resolve", return_value=release),
            patch.object(mod.time, "sleep") as wait,
            patch.object(mod, "verify_running_gross_env") as verify,
        ):
            mod.verify_started_v4_environment(unit, release, state)
            wait.assert_called_once()
            verify.assert_called_once_with(unit, mod.SCOPE)

    def test_gross_readback_rejects_a_genuine_runtime_mismatch_without_retry(self):
        unit, release = self.target.unit, self.target.release
        state = {"ActiveState": "active", "SubState": "running", "MainPID": "456",
                 "NRestarts": "0", "WorkingDirectory": str(release)}
        node = b"/usr/bin/node\0node_modules/.bin/tsx\0scripts/v12-v4-production-runner.ts\0--daemon\0"
        with (
            patch.object(mod.boot, "run_state", return_value=state),
            patch.object(mod.Path, "read_bytes", return_value=node),
            patch.object(mod.Path, "resolve", return_value=release),
            patch.object(mod.time, "sleep") as wait,
            patch.object(mod, "verify_running_gross_env",
                         side_effect=RuntimeError("DD30_EFFECTIVE_GROSS_MISMATCH")) as verify,
        ):
            with self.assertRaisesRegex(RuntimeError, "DD30_EFFECTIVE_GROSS_MISMATCH"):
                mod.verify_started_v4_environment(unit, release, state)
            verify.assert_called_once_with(unit, mod.SCOPE)
            wait.assert_not_called()

    def test_recovery_preserves_fail_closed_hype_and_rejects_another_invalid_permit(self):
        target = mod.transition_from_plan({**self.plan, "sourceSha": mod.V4_Q102_HELD_FRESHNESS}, active=True)
        rows = {"runners": [{"scope": "HYPE_TREND_LONG", "sha": mod.HYPE_GUARD_SAFETY_SOURCE}]}
        states = {"HYPE_TREND_LONG": {"OrderPermitCurrent": False}, "V12_V4": {"OrderPermitCurrent": True}}
        with (
            patch.object(mod.boot, "inspect_units", return_value=states),
            patch.object(mod, "verify_expired_hype_remains_held") as verify_hype,
        ):
            self.assertEqual(mod.verify_recovery_cohort(rows, target), states)
            verify_hype.assert_called_once()
            states["V12_V4"]["OrderPermitCurrent"] = False
            with self.assertRaisesRegex(ValueError, "V4_REPAIR_PEER_ORDER_AUTHORITY_NOT_CURRENT"):
                mod.verify_recovery_cohort(rows, target)

    def test_recovery_does_not_accept_unproven_legacy_foreign_positions(self):
        target = mod.transition_from_plan({**self.plan, "sourceSha": mod.V4_Q102_HELD_FRESHNESS}, active=True)
        transaction = object.__new__(mod.Repair)
        transaction._transition = target
        foreign = [{"owner": "Q102", "symbol": "FETUSDT", "side": "SHORT", "qty": 776}]
        journal = {"schema": 2, "releaseSha": target.predecessor,
                   "state": {"foreign": foreign, "legs": {}}, "intents": {}, "protections": {}}
        with (
            patch.object(mod, "read_known_file", side_effect=lambda *_: ({"uid": 1000}, json.dumps(journal).encode())),
            patch.object(mod, "verified_q102_settlement_mark", return_value=False) as witness,
        ):
            with self.assertRaisesRegex(ValueError, "V4_ACTIVE_LOCAL_EXECUTION_NOT_FLAT"):
                transaction.verify_predecessor_state()
            witness.return_value = True
            transaction.verify_predecessor_state()
            self.assertEqual(journal["state"]["foreign"], foreign)

    def test_foreign_position_pending_intent_and_active_stop_remain_hard_blocks(self):
        obj = object.__new__(mod.Repair)
        obj._transition = self.target
        journal = {"schema": 2, "releaseSha": self.target.predecessor,
                   "state": {"foreign": [], "legs": {"leg": {"status": "CLOSED"}}},
                   "intents": {"intent": {"stage": "TERMINAL"}},
                   "protections": {"protection": {"phase": "CLOSED"}}}
        with patch.object(mod, "read_known_file", side_effect=lambda *_: ({"uid": 1000}, json.dumps(journal).encode())):
            obj.verify_predecessor_state()
            journal["state"]["foreign"] = [{"owner": "Q102", "qty": 1}]
            with self.assertRaisesRegex(ValueError, "V4_ACTIVE_LOCAL_EXECUTION_NOT_FLAT"):
                obj.verify_predecessor_state()
            journal["state"]["foreign"] = []
            journal["intents"]["intent"]["stage"] = "UNKNOWN"
            with self.assertRaisesRegex(ValueError, "V4_ACTIVE_LOCAL_EXECUTION_NOT_FLAT"):
                obj.verify_predecessor_state()
            journal["intents"]["intent"]["stage"] = "TERMINAL"
            journal["protections"]["protection"]["phase"] = "STOP_CONFIRMED"
            with self.assertRaisesRegex(ValueError, "V4_ACTIVE_LOCAL_EXECUTION_NOT_FLAT"):
                obj.verify_predecessor_state()


if __name__ == "__main__":
    unittest.main()
