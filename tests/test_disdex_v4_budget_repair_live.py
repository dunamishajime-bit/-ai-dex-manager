import copy
import json
from pathlib import Path, PurePosixPath
import shlex
import sys
import unittest
from unittest.mock import Mock, patch

DEPLOY = Path(__file__).resolve().parents[1] / "scripts/ops/deploy"
sys.path.insert(0, str(DEPLOY))
import disdex_v4_budget_repair_live as mod
from disdex_stable4_dd30_monitor_cutover import check_running_gross_env


class V4BudgetRepairTests(unittest.TestCase):
    def test_entry_roundtrip_cutover_only_allows_the_reconciled_stopped_predecessor(self):
        transition = mod.transition_from_plan({
            "previousSourceSha": mod.V4_ENTRY_HOLD_RECOVERY,
            "sourceSha": mod.V4_ENTRY_ROUNDTRIP_RECOVERY,
            "bundlePlanSha256": "a" * 64,
            "childPlanSha256": "b" * 64,
            "issuancePlanSha256": "c" * 64,
            "issuanceControlSha": "d" * 40,
        }, active=True)
        self.assertFalse(transition.active_predecessor)
        self.assertIn(transition.source, mod.LIVE_BROKER_RELEASES)
        verify_hype = mod.verified_held_hype_for_transition(transition)
        with patch.object(mod, "verify_expired_hype_remains_held") as verify:
            verify_hype("plan", "state")
        verify.assert_called_once_with("plan", "state", expected_source=mod.HYPE_GUARD_SUCCESSOR_SAFETY_SOURCE)
        self.assertEqual(mod.expected_hype_companion_digest(transition, "lib/v12-v4-runner-engine.ts", "old"),
                         mod.ENTRY_ROUNDTRIP_ENGINE_DIGEST)
        self.assertEqual(mod.expected_hype_companion_digest(transition, "lib/v12-v4-peer-state-owners.ts", "old"), "old")

    def test_lease_wait_can_begin_before_lease_and_never_counts_as_a_completed_idle_tick(self):
        scope = "IDLE_PRIORITY_SHORT"
        sha = "a" * 40
        unit = f"disdex-idle-priority-short@{sha}.service"
        row = {"scope": scope, "sha": sha, "unit": unit}
        peer = {"schema": "disdex-runner-tick/v1", "runnerId": scope,
                "runtimeSha": sha, "expectedSha": sha, "serviceUnit": unit, "mode": "LIVE", "mainPid": 20,
                "workingDirectory": str(mod.boot.RELEASES / sha), "newOrdersAllowed": False, **mod.COUNTERS}
        previous = {**peer, "status": "no-change", "tickStartedAt": 9800, "tickCompletedAt": 10000}
        waiting = {**peer, "status": "locked", "reason": mod.PEER_LOCK_REASONS[scope],
                   "tickStartedAt": 10600, "tickCompletedAt": 11100}
        with (patch.object(mod.boot, "now", return_value=12000),
              patch.object(Path, "read_bytes", return_value=("0::/system.slice/" + unit).encode())):
            def attest(tick, earlier=previous):
                return mod.completed_peer_tick_during_lease(row, 10, 9000, 11000, tick, earlier)

            self.assertEqual(attest(waiting), previous["tickCompletedAt"])
            self.assertIsNone(attest({**waiting, "tickCompletedAt": 10999}))
            self.assertIsNone(attest({**waiting, "ordersSent": 1}))
            self.assertIsNone(attest({**waiting, "reason": "IDLE_OTHER_BARRIER"}))
            self.assertIsNone(attest(waiting, None))
            self.assertIsNone(attest(waiting, {**previous, "tickCompletedAt": 11050}))

    def test_stopped_recovery_wires_live_budget_only_for_the_verified_replacement(self):
        plan = {"previousSourceSha": mod.V4_H48_CERTIFICATE_RETRY,
                "sourceSha": mod.V4_BUDGET_PRIORITY_RECOVERY,
                "bundlePlanSha256": "a" * 64, "childPlanSha256": "b" * 64,
                "issuancePlanSha256": "c" * 64, "issuanceControlSha": "d" * 40}
        transition = mod.transition_from_plan(plan)
        self.assertFalse(transition.active_predecessor)
        self.assertEqual(transition.source, mod.refresh.BUDGET_PRIORITY_RELEASE)
        self.assertTrue(mod.uses_canonical_v4_margin_guard(transition.source))
        self.assertEqual(mod.v4_public_paths(transition.source)["refreshLease"].name, transition.source + ".json")
        template = b"[Unit]\n[Service]\nRestrictAddressFamilies=AF_UNIX\n"
        self.assertEqual(mod.render_budget_broker(template, transition),
                         b"[Unit]\n[Service]\nEnvironment=DISDEX_V4_BUDGET_BROKER_MODE=LIVE\nRestrictAddressFamilies=AF_UNIX\n")
        prior = mod.transition_from_plan({**plan, "previousSourceSha": mod.SOURCE})
        self.assertEqual(mod.render_budget_broker(template, prior), template)
        with self.assertRaisesRegex(ValueError, "V4_ACTIVE_TRANSITION_INVALID"):
            mod.transition_from_plan(plan, active=True)
        with self.assertRaisesRegex(ValueError, "V4_REPAIR_BUDGET_BROKER_TEMPLATE_INVALID"):
            mod.render_budget_broker(template + b"Environment=DISDEX_V4_BUDGET_BROKER_MODE=READ_ONLY\n", transition)

    def test_peer_review_repair_is_an_exact_stopped_live_broker_transition(self):
        planned = {"previousSourceSha": mod.V4_BUDGET_PRIORITY_RECOVERY,
                   "sourceSha": mod.V4_PEER_REVIEW_RECOVERY,
                   "bundlePlanSha256": "a" * 64, "childPlanSha256": "b" * 64,
                   "issuancePlanSha256": "c" * 64, "issuanceControlSha": "d" * 40}
        transition = mod.transition_from_plan(planned)
        self.assertFalse(transition.active_predecessor)
        self.assertEqual(transition.source, mod.refresh.PEER_REVIEW_RELEASE)
        self.assertIn(transition.source, mod.refresh.CAPACITY_V4_RELEASES)
        self.assertEqual(mod.v4_public_paths(transition.source)["refreshLease"].name, transition.source + ".json")
        self.assertIn(mod.LIVE_BROKER_MODE, mod.render_budget_broker(b"[Service]\n", transition))
        for path, digest in mod.PEER_REVIEW_COMPANION_DIGESTS.items():
            self.assertEqual(mod.expected_hype_companion_digest(transition, path, "f" * 64), digest)
        self.assertNotEqual(mod.transition_from_plan({**planned, "previousSourceSha": mod.SOURCE}).source,
                            transition.source)
        with self.assertRaisesRegex(ValueError, "V4_ACTIVE_TRANSITION_INVALID"):
            mod.transition_from_plan(planned, active=True)

    def test_api_wait_reduction_uses_only_the_active_verified_predecessor(self):
        plan = {"previousSourceSha": mod.V4_PEER_REVIEW_RECOVERY,
                "sourceSha": mod.V4_API_WAIT_REDUCTION,
                "bundlePlanSha256": "a" * 64, "childPlanSha256": "b" * 64,
                "issuancePlanSha256": "c" * 64, "issuanceControlSha": "d" * 40}
        transition = mod.transition_from_plan(plan, active=True)
        self.assertTrue(transition.active_predecessor)
        self.assertIn(transition.source, mod.refresh.CAPACITY_V4_RELEASES)
        self.assertIn(mod.LIVE_BROKER_MODE, mod.render_budget_broker(b"[Service]\n", transition))
        self.assertEqual(mod.expected_hype_companion_digest(transition, "lib/v12-v4-runner-engine.ts", "f" * 64),
                         mod.API_WAIT_ENGINE_DIGEST)
        self.assertEqual(mod.expected_hype_companion_digest(transition, "lib/v12-v4-hype-native-peer.ts", "f" * 64),
                         "f" * 64)
        self.assertNotEqual(mod.transition_from_plan(plan).source, transition.source)
        with self.assertRaisesRegex(ValueError, "V4_ACTIVE_TRANSITION_INVALID"):
            mod.transition_from_plan({**plan, "previousSourceSha": mod.V4_BUDGET_PRIORITY_RECOVERY}, active=True)

    def test_entry_hold_recovery_requires_the_exact_active_predecessor(self):
        plan = {
            "previousSourceSha": mod.V4_IDLE_STALE_RECOVERY,
            "sourceSha": mod.V4_ENTRY_HOLD_RECOVERY,
            "bundlePlanSha256": "a" * 64,
            "childPlanSha256": "b" * 64,
            "issuancePlanSha256": "c" * 64,
            "issuanceControlSha": "d" * 40,
        }
        transition = mod.transition_from_plan(plan, active=True)
        self.assertTrue(transition.active_predecessor)
        self.assertIn(transition.source, mod.refresh.CAPACITY_V4_RELEASES)
        self.assertIn(mod.LIVE_BROKER_MODE, mod.render_budget_broker(b"[Service]\n", transition))
        self.assertTrue(mod.uses_canonical_v4_margin_guard(transition.source))
        self.assertEqual(mod.expected_hype_companion_digest(
            transition, "lib/v12-v4-runner-engine.ts", "f" * 64), mod.ENTRY_HOLD_ENGINE_DIGEST)
        self.assertEqual(mod.expected_hype_companion_digest(
            transition, "lib/v12-v4-hype-native-peer.ts", "f" * 64), "f" * 64)
        self.assertNotEqual(mod.transition_from_plan(plan).source, transition.source)
        with self.assertRaisesRegex(ValueError, "V4_ACTIVE_TRANSITION_INVALID"):
            mod.transition_from_plan({**plan, "previousSourceSha": mod.V4_API_WAIT_REDUCTION}, active=True)

    def test_idle_stale_recovery_requires_the_exact_stopped_v4(self):
        plan = {
            "previousSourceSha": mod.V4_API_WAIT_REDUCTION,
            "sourceSha": mod.V4_IDLE_STALE_RECOVERY,
            "bundlePlanSha256": "b" * 64,
            "childPlanSha256": "c" * 64,
            "issuancePlanSha256": "d" * 64,
            "issuanceControlSha": "e" * 40,
        }
        transition = mod.transition_from_plan(plan)
        self.assertFalse(transition.active_predecessor)
        self.assertEqual(transition.predecessor, mod.V4_API_WAIT_REDUCTION)
        self.assertEqual(transition.source, mod.V4_IDLE_STALE_RECOVERY)
        self.assertIn(transition.source, mod.LIVE_BROKER_RELEASES)
        self.assertIn(transition.source, mod.refresh.CAPACITY_V4_RELEASES)
        self.assertTrue(mod.uses_canonical_v4_margin_guard(transition.source))
        self.assertEqual(
            mod.expected_hype_companion_digest(transition, "lib/v12-v4-peer-state-owners.ts", "f" * 64),
            mod.IDLE_STALE_COMPANION_DIGESTS["lib/v12-v4-peer-state-owners.ts"],
        )
        self.assertEqual(
            mod.expected_hype_companion_digest(transition, "lib/v12-v4-production-lifecycle.ts", "f" * 64),
            "f" * 64,
        )
        self.assertEqual(mod.v4_public_paths(transition.source)["time37"].stem, transition.source)
        with self.assertRaisesRegex(ValueError, "V4_ACTIVE_TRANSITION_INVALID"):
            mod.transition_from_plan(plan, active=True)
        other = mod.transition_from_plan({**plan, "previousSourceSha": "a" * 40})
        self.assertNotEqual(other.source, transition.source)

    def test_idle_review_consumes_the_signed_flat_gate_receipt(self):
        now = 300_000
        raw = {"status": "ASTER_READONLY_ACCOUNT_DIAGNOSTIC_PASS", "observedAt": now - 50,
               "positions": [], "openOrders": [], "ordersSent": 0, "cancelsSent": 0, "positionChangesSent": 0}
        output = Mock(returncode=0, stdout=json.dumps(raw), stderr="")
        with patch.object(mod.gate, "wait_for_aster_rate_budget_quiet"), patch.object(mod.gate, "_now_ms", return_value=now), \
                patch.object(mod.gate.subprocess, "run", return_value=output):
            receipt = mod.gate._safe_flat_get(PurePosixPath("/home/deploy/disdex-trading/releases") / ("a" * 40))
        mod.idle_review.require_signed_flat_receipt(receipt, now)
        for invalid in ({**receipt, "orders": 1}, {**receipt, "positions": 1}, {**receipt, "observedAt": 1},
                        {**receipt, "observedAt": now + 1}, {**receipt, "orders": False}, raw):
            with self.assertRaisesRegex(ValueError, "V4_IDLE_SIGNED_FLATNESS_MISSING"):
                mod.idle_review.require_signed_flat_receipt(invalid, now)

    def test_idle_closed_review_requires_flat_and_exact_q102_exit(self):
        check = mod.idle_review
        idle_sha, q102_sha, key = "a" * 40, "b" * 40, "c" * 64
        cid = ("q102v1-exit-" + key)[:36]
        entry_cid = ("q102v1-entry-" + "d" * 64)[:36]
        idle = {"schema": "disdex-idle-priority-state/v2", "runtimeSha": idle_sha,
                "positions": [], "pending": None, "manualReview": check.REVIEW, "updatedAt": 200}
        raw = mod.gate.canonical(idle)
        q102 = {"version": 1, "strategyId": check.Q102_SCOPE, "mode": "LIVE", "runtimeCommitSha": q102_sha,
                "lastCompletedIdempotencyKey": key, "lastReconciledAt": 300,
                "initialDaemonReconciliation": {"runtimeCommitSha": q102_sha}}
        pending_row = {"strategyId": check.Q102_SCOPE, "symbol": check.SYMBOL,
                       "side": "SHORT", "status": "RELEASED", "updatedAt": 190}
        pending = {"schema": "disdex-pending-exposure/v1", "accountScope": "ASTER_FUTURES",
                   "updatedAt": 400, "entries": [pending_row]}
        proof = {"idleSourceSha": idle_sha, "idleStateSha256": mod.gate.sha256(raw),
                 "q102SourceSha": q102_sha, "closeClientSha256": mod.gate.sha256(cid.encode()),
                 "closeOrderIdSha256": "d" * 64, "closeAt": 290, "entryAt": 189, "entryReservationUpdatedAt": 190}

        self.assertTrue(check.validate_review(proof, idle, raw, q102, pending, 401))
        with self.assertRaisesRegex(ValueError, "V4_IDLE_REVIEW_HAS_LOCAL_EXPOSURE"):
            check.validate_review(proof, {**idle, "pending": {"stage": "submitted"}}, raw, q102, pending, 401)
        with self.assertRaisesRegex(ValueError, "V4_IDLE_REVIEW_BASELINE_CHANGED"):
            check.validate_review(proof, idle, raw + b" ", q102, pending, 401)
        with self.assertRaisesRegex(ValueError, "V4_IDLE_Q102_CLOSE_NOT_RECONCILED"):
            check.validate_review(proof, idle, raw, {**q102, "position": {"symbol": check.SYMBOL}}, pending, 401)
        self.assertTrue(check.validate_review(proof, idle, raw, {**q102, "lastCompletedIdempotencyKey": "f" * 64},
                                              pending, 401))
        entry = {"runner": "Q102", "symbol": check.SYMBOL, "orderId": "5001",
                 "clientOrderId": entry_cid, "reduceOnly": False}
        exit_row = {"runner": "Q102", "symbol": check.SYMBOL, "orderId": "5002",
                    "clientOrderId": cid, "reduceOnly": True}
        bound = {**proof, "closeOrderIdSha256": mod.gate.sha256(b"5002")}
        book = {"schema": "stable4-live-private-book/v1", "orders": {"entry": entry, "exit": exit_row},
                "fills": {"entry": {"symbol": check.SYMBOL, "side": "SELL", "orderId": "5001", "time": 189}}}
        self.assertEqual(check.historical_orders(bound, book),
                         {"entry": entry, "exit": exit_row, "entryAt": 189, "closeAt": 290})
        for changed in ({**exit_row, "runner": "IDLE"}, {**exit_row, "orderId": "5003"},
                        {**exit_row, "clientOrderId": "q102v1-exit-" + "e" * 24}):
            with self.assertRaisesRegex(ValueError, "V4_IDLE_HISTORICAL_Q102_OWNERSHIP_UNPROVED"):
                check.historical_orders(bound, {**book, "orders": {**book["orders"], "exit": changed}})
        with self.assertRaisesRegex(ValueError, "V4_IDLE_PENDING_REGISTRY_NOT_PROVED_FLAT"):
            check.validate_review(proof, idle, raw, q102, pending, 200_001)
        with self.assertRaisesRegex(ValueError, "V4_IDLE_PENDING_REGISTRY_NOT_PROVED_FLAT"):
            check.validate_review(proof, idle, raw, q102,
                                  {**pending, "entries": [{**pending_row, "status": "SUBMITTED"}]}, 401)
        with self.assertRaisesRegex(ValueError, "V4_IDLE_RENDER_OWNER_UNPROVED"):
            check.validate_review(proof, idle, raw, q102,
                                  {**pending, "entries": [{**pending_row, "strategyId": check.IDLE_SCOPE}]}, 401)
        self.assertIsNone(check.validate_review(proof, {**idle, "manualReview": None}, raw, q102, pending, 401))

    def test_dd_rejection_release_keeps_exact_active_predecessor_and_refresh_overlays(self):
        previous = mod.V4_GUARD_RECOVERY
        source = "c46ce929d783651357a63d60422bde49a42926a9"
        plan = {"previousSourceSha": previous, "sourceSha": source,
                "bundlePlanSha256": "a" * 64, "childPlanSha256": "b" * 64,
                "issuancePlanSha256": "c" * 64, "issuanceControlSha": "d" * 40}
        self.assertTrue(mod.transition_from_plan(plan, active=True).active_predecessor)
        self.assertEqual(mod.v4_public_paths(source)["refreshLease"].name, source + ".json")
        self.assertIn(source, mod.refresh.CAPACITY_V4_RELEASES)
        with self.assertRaisesRegex(ValueError, "V4_ACTIVE_TRANSITION_INVALID"):
            mod.transition_from_plan({**plan, "previousSourceSha": mod.LOCK_SHORTENED_V4}, active=True)

    def test_dd_rejection_launch_keeps_canonical_margin_guard_after_inherited_env(self):
        plan = {"previousSourceSha": mod.V4_GUARD_RECOVERY, "sourceSha": mod.V4_DD_REJECTION_REPAIR,
                "bundlePlanSha256": "a" * 64, "childPlanSha256": "b" * 64,
                "issuancePlanSha256": "c" * 64, "issuanceControlSha": "d" * 40}
        transition = mod.transition_from_plan(plan, active=True)
        locations = {part: Path("/test") / part for part in ("dropin_dir", "overlay_source", "common", "env")}
        with (patch.object(mod, "read_broker_template", return_value=b"broker"),
              patch.object(mod.gate, "RELEASE_ROOT", PurePosixPath("/home/deploy/disdex-trading/releases"))):
            config = mod.read_configs({"artifacts": []}, locations, transition)
        lines = config[locations["dropin_dir"] / mod.FINAL].decode().splitlines()
        start = next(line for line in lines if line.startswith("ExecStart=/bin/sh -ec "))
        exports = shlex.split(shlex.split(start.removeprefix("ExecStart="))[2].split(";", 1)[0])[1:]
        for key, value in mod.gate.V4_MARGIN_GUARD_ENV.items():
            self.assertEqual([part for part in exports if part.startswith(key + "=")], [f"{key}={value}"])

    def test_margin_guard_repair_is_bound_to_the_failed_current_v4(self):
        identity = {"previousSourceSha": mod.LOCK_SHORTENED_V4, "sourceSha": mod.V4_GUARD_RECOVERY,
                    "bundlePlanSha256": "a" * 64, "childPlanSha256": "b" * 64,
                    "issuancePlanSha256": "c" * 64, "issuanceControlSha": "d" * 40}
        transition = mod.transition_from_plan(identity, active=True)
        self.assertFalse(transition.active_predecessor)
        self.assertEqual(transition.old_unit, f"disdex-v12-v4@{mod.LOCK_SHORTENED_V4}.service")
        invalid = {**identity, "previousSourceSha": mod.SOURCE}
        with self.assertRaisesRegex(ValueError, "V4_ACTIVE_TRANSITION_INVALID"):
            mod.transition_from_plan(invalid, active=True)

    def active_transition(self):
        return mod.transition_from_plan({
            "previousSourceSha": mod.SOURCE,
            "sourceSha": mod.LOCK_SHORTENED_V4,
            "bundlePlanSha256": "a" * 64,
            "childPlanSha256": "b" * 64,
            "issuancePlanSha256": "c" * 64,
            "issuanceControlSha": "d" * 40,
        }, active=True)

    def test_active_predecessor_is_not_a_general_source_override(self):
        transition = self.active_transition()
        self.assertEqual(transition.old_unit, mod.UNIT)
        self.assertEqual(transition.source, mod.LOCK_SHORTENED_V4)
        self.assertNotEqual(transition.marker, mod.MARKER)
        with self.assertRaisesRegex(ValueError, "V4_ACTIVE_TRANSITION_INVALID"):
            mod.transition_from_plan({"previousSourceSha": mod.OLD, "sourceSha": mod.LOCK_SHORTENED_V4}, active=True)

    def test_active_predecessor_requires_flat_journal_and_terminal_protection(self):
        obj = object.__new__(mod.Repair)
        obj._transition = self.active_transition()
        eligible = {"schema": 2, "releaseSha": mod.SOURCE,
                    "state": {"foreign": [], "legs": {"old": {"status": "CLOSED"}}},
                    "intents": {"old": {"stage": "TERMINAL"}}, "protections": {"old": {"phase": "CLOSED"}}}
        with patch.object(mod, "read_known_file", return_value=({"uid": 1000}, json.dumps(eligible).encode())):
            obj.verify_predecessor_state()
        for group, key, changed in (("legs", "status", "PENDING_EXIT"), ("intents", "stage", "UNKNOWN"),
                                    ("protections", "phase", "STOP_CONFIRMED")):
            current = copy.deepcopy(eligible)
            (current["state"] if group == "legs" else current)[group]["old"][key] = changed
            with (patch.object(mod, "read_known_file", return_value=({"uid": 1000}, json.dumps(current).encode())),
                  self.assertRaisesRegex(ValueError, "V4_ACTIVE_LOCAL_EXECUTION_NOT_FLAT")):
                obj.verify_predecessor_state()

    def test_active_drain_signed_reconciliation_precedes_systemd_stop(self):
        obj = object.__new__(mod.Repair)
        obj._transition = self.active_transition()
        obj.confirm_safety = Mock()
        obj.confirm_release = Mock()
        obj.signed_flat = Mock(side_effect=ValueError("ASTER_SIGNED_GET_NOT_FLAT"))
        obj.drained = False
        lease = Mock(spec=["assert_held"])
        with patch.object(mod.gate, "systemctl") as ctl:
            with self.assertRaisesRegex(ValueError, "ASTER_SIGNED_GET_NOT_FLAT"):
                obj.capture(Path("/transaction"), lease)
            ctl.assert_not_called()
        lease.assert_held.assert_called_once_with()
        obj.confirm_safety.assert_called_once_with(wait_for_dd=True)
        self.assertFalse(obj.drained)

    def test_active_rollback_restarts_previous_runtime_after_restore(self):
        obj = object.__new__(mod.Repair)
        obj._transition = self.active_transition()
        obj.committed = obj.masked = False
        obj.drained = obj.old_broker_running = True
        obj.boot_raw = b"previous"
        obj.snapshot = Path("/previous")
        obj.snapshot_digest = "b" * 64
        obj.installed = {}
        obj.write_paths = [Path("/the-execution-state")]
        obj.signed_flat = Mock()
        obj.confirm_safety = Mock()
        ids = []
        restored = dict(ActiveState="active", SubState="running", MainPID="90", NRestarts="0",
                        WorkingDirectory=str(mod.gate.RELEASE_ROOT / mod.SOURCE))
        with (patch.object(mod, "immutable_bytes", return_value=obj.boot_raw),
              patch.object(mod, "restore_known_files", side_effect=lambda *args: ids.append("state")),
              patch.object(mod, "fingerprints"), patch.object(mod, "quiescent", return_value=True),
              patch.object(mod.boot, "run_state", return_value=restored),
              patch.object(mod.gate, "systemctl", side_effect=lambda *args: ids.append(args)),
              patch.object(Path, "exists", return_value=False), patch.object(Path, "is_symlink", return_value=False)):
            obj.rollback(Mock(assert_held=Mock()))
        self.assertLess(ids.index(("stop", obj.transition.unit)), ids.index("state"))
        self.assertLess(ids.index("state"), ids.index(("start", obj.transition.old_unit)))

    def test_warmup_waits_for_real_progress_without_accepting_old_ticks(self):
        for timings, expected_error in [((), True), ((202, 462, 723), False), ((202,), True)]:
            with self.subTest(timings=timings):
                obj = object.__new__(mod.Repair)
                obj.runtime = dict(ActiveState="active", SubState="running", MainPID="800", NRestarts="0",
                                   WorkingDirectory="/release")
                idle = "IDLE_PRIORITY_SHORT"
                obj.peers = {"runners": [{"scope": idle}]}
                obj.confirm_safety = Mock(return_value={idle: {"MainPID": "801"}})
                clock = [0]

                def sleep(seconds):
                    clock[0] += seconds

                def tick_at(row, pid, floor, *, capture=None):
                    if row["scope"] == idle:
                        if 480 <= clock[0] <= 483:
                            capture[idle] = {"tickCompletedAt": 480, "mainPid": pid, "status": "no-change"}
                            return 480
                        return None
                    return max((tick for tick in timings if tick <= clock[0]), default=None)

                with (patch.object(mod.time, "monotonic", side_effect=lambda: clock[0]),
                      patch.object(mod.time, "sleep", side_effect=sleep),
                      patch.object(mod.boot, "process_start_floor", return_value=1),
                      patch.object(mod.boot, "run_state", return_value=obj.runtime),
                      patch.object(mod.boot, "tick_at", side_effect=tick_at),
                      patch.object(mod, "quiescent", return_value=True),
                      patch.object(mod, "acquire_deployment_lock"),
                      patch.object(Path, "exists", return_value=False),
                      patch.object(Path, "is_symlink", return_value=False)):
                    if expected_error:
                        with self.assertRaisesRegex(ValueError, "V4_REPAIR_THREE_TICKS_NOT_PROVED"):
                            obj.warm(1)
                    else:
                        obj.warm(1)
                        self.assertEqual(obj.peer_ticks[idle], {"tickCompletedAt": 480, "mainPid": 801, "status": "no-change"})
                    self.assertEqual(obj.cycles, list(timings))

    def test_launch_overrides_all_inherited_gross_inputs(self):
        locations = {key: Path("/test") / key for key in ("dropin_dir", "overlay_source", "common", "env")}
        with (patch.object(mod, "read_broker_template", return_value=b"broker"),
              patch.object(mod.gate, "RELEASE_ROOT", PurePosixPath("/home/deploy/disdex-trading/releases"))):
            config = mod.read_configs({"artifacts": []}, locations)
        lines = config[locations["dropin_dir"] / mod.FINAL].decode().splitlines()
        start = next(line for line in lines if line.startswith("ExecStart=/bin/sh -ec "))
        script = shlex.split(start.removeprefix("ExecStart="))[2]
        inherited = dict.fromkeys(mod.adopted_gross_env(mod.SCOPE), "0.5")
        inherited.update(item.split("=", 1) for item in shlex.split(script.split(";", 1)[0])[1:])
        current = b"\0".join(f"{key}={value}".encode() for key, value in inherited.items())
        check_running_gross_env(current, mod.SCOPE)

    def test_single_v4_selected_other_six_boot_rows_unchanged(self):
        rows = [{"scope": scope, "sha": mod.OLD if scope == mod.SCOPE else "1" * 40,
                 "unit": mod.OLD_UNIT if scope == mod.SCOPE else scope,
                 "artifacts": [[f"/example/{scope}", "1" * 64]]} for scope in mod.boot.TAGS]
        original = {"runners": rows, "holdSha256": mod.HOLD}
        saved = copy.deepcopy(original)
        predecessor, peers = mod.split_boot(original)
        self.assertEqual(predecessor["scope"], mod.SCOPE)
        self.assertEqual(peers["runners"], [row for row in rows if row["scope"] != mod.SCOPE])
        self.assertEqual(saved, original)
        original["runners"].append(rows[0])
        with self.assertRaisesRegex(ValueError, "V4_REPAIR_BOOT_RUNNER_SET_INVALID"):
            mod.split_boot(original)

    def test_target_source_exact_for_time37_files(self):
        old = mod.v4_public_paths(mod.OLD)
        new = mod.v4_public_paths(mod.SOURCE)
        self.assertEqual(old.keys(), new.keys())
        self.assertEqual({key for key in old if old[key] != new[key]}, {"refreshLease", "time37"})
        with self.assertRaisesRegex(ValueError, "CAPACITY_V4_AUTHORITY_SOURCE_INVALID"):
            mod.v4_public_paths("f" * 40)

    def test_peer_bundle_members_never_receive_new_plans_or_shas(self):
        rows = [{"runner": name, "sourceSha": "1" * 40, "planSha256": "1" * 64}
                for name in mod.gate.RUNNER_SPECS]
        old = {"runners": copy.deepcopy(rows)}
        for row in rows:
            name = row["runner"]
            row.update(previousSourceSha=row["sourceSha"], operation=mod.gate.RUNNER_SPECS[name]["operation"], scope=name)
            if name == mod.SCOPE:
                row.update(sourceSha=mod.SOURCE, planSha256=mod.CHILD_PLAN)
        bundle = dict(schema="STABLE4_RUNNER_BUNDLE_MANIFEST_V1", sourceSha=mod.SOURCE, scope=mod.gate.BUNDLE_SCOPE, operation=mod.gate.BUNDLE_OPERATION,
                      preparationOnly=True, ordersEnabled=True, globalHoldSha256=mod.HOLD, runners=rows)
        def run():
            raw = json.dumps(bundle).encode()
            with patch.object(mod, "BUNDLE", mod.gate.sha256(raw)):
                return mod.validate_bundle(raw, old)
        self.assertEqual(run(), bundle)
        peer = next(row for row in rows if row["runner"] != mod.SCOPE)
        peer["planSha256"] = "a" * 64
        with self.assertRaisesRegex(ValueError, "V4_REPAIR_PEER_AUTHORITY_CHANGED"):
            run()

    def test_rollback_rejects_possible_committed_authority_before_service_change(self):
        obj = object.__new__(mod.Repair)
        obj.committed = True
        with patch.object(mod.gate, "systemctl") as ctl:
            with self.assertRaisesRegex(ValueError, "V4_REPAIR_ROLLBACK_REQUIRES_AUDIT"):
                obj.rollback(Mock())
            ctl.assert_not_called()

    def test_destination_collision_is_detected_before_installs(self):
        obj = object.__new__(mod.Repair)
        obj.mask = Path("/v4-mask")
        obj.locations = {key: Path("/") / key for key in ("permit", "env", "overlay_source", "permit_module")}
        obj.public = {"time37": Path("/time37"), "refreshLease": Path("/lease")}
        obj.units = {Path("/new-test-unit.service"): b"unit"}
        def exists(path):
            return path == obj.locations["permit"]
        with (patch.object(mod.gate, "_validate_candidate_source_for_readiness"),
              patch.object(mod, "immutable_bytes", return_value=b"source"),
              patch.object(mod, "read_known_file", return_value=({"mode": 0o444, "gid": 1000}, b"source")),
              patch.object(mod, "quiescent", return_value=True),
              patch.object(mod.refresh, "refresh_units_for_release", return_value=(b"service", b"timer")),
              patch.object(mod, "inspected_refresh_residue", return_value=None),
              patch.object(mod.boot, "sysctl", side_effect=["enabled", "active"]),
              patch.object(Path, "exists", exists), patch.object(Path, "is_symlink", return_value=False)):
            with self.assertRaisesRegex(ValueError, "V4_REPAIR_DESTINATION_EXISTS"):
                obj.confirm_release()


    def test_exact_inactive_refresh_residue_is_the_only_allowed_previous_file(self):
        path = Path("/etc/systemd/system") / (mod.REFRESH + ".service")
        raw = b"rendered service"
        exact = {"uid": 0, "gid": 0, "mode": 0o644, "sha256": mod.gate.sha256(raw)}
        with (patch.object(mod, "FAILED_REFRESH_UNIT_SHA256", exact["sha256"]),
              patch.object(mod, "read_known_file", return_value=(exact, raw)),
              patch.object(mod, "quiescent", return_value=True)):
            self.assertEqual(mod.inspected_refresh_residue(path, raw), raw)
            with self.assertRaisesRegex(ValueError, "V4_REPAIR_REFRESH_RESIDUE_UNRECOGNIZED"):
                mod.inspected_refresh_residue(path, b"different layout")

    def test_repair_installs_unit_with_existing_immutable_default(self):
        obj = object.__new__(mod.Repair)
        obj.installed = {}
        path = mod.SYSTEMD / (mod.REFRESH + ".service")
        with (patch.object(Path, "exists", return_value=True),
              patch.object(Path, "resolve", lambda self: self),
              patch.object(mod.gate, "trusted_dir"),
              patch.object(mod.gate, "install_exact") as install):
            obj.install(path, b"root-only service")
        install.assert_called_once_with(path, b"root-only service")
        self.assertEqual(obj.installed, {path: b"root-only service"})

    def test_lineage_retries_only_exact_lock_or_budget_contention_with_fresh_read(self):
        errors = [
            ValueError("V4_EXECUTION_LINEAGE_MIGRATION_FAILED:V4_ACTIVE_REBIND_ACCOUNT_LOCK_BUSY"),
            ValueError("V4_EXECUTION_LINEAGE_MIGRATION_FAILED:ASTER_GLOBAL_RATE_BUDGET_SATURATED:5201"),
            {"status": "V4_EXECUTION_LINEAGE_MIGRATED"},
        ]
        flat = Mock(side_effect=[{"observedAt": i} for i in range(3)])
        with (patch.object(mod, "quiescent", return_value=True),
              patch.object(mod, "read_known_file", return_value=({}, b"same lineage")),
              patch.object(mod.gate, "_migrate_v4_execution_lineage_if_needed", side_effect=errors) as migrate,
              patch.object(mod.time, "sleep") as wait):
            self.assertEqual(mod.migrate_lineage(flat), errors[-1])
        self.assertEqual(flat.call_count, 3)
        self.assertEqual(migrate.call_count, 3)
        self.assertEqual([c.args for c in wait.call_args_list], [(2,), (4,)])

    def test_lineage_mismatch_and_partial_write_are_never_retried(self):
        busy = "V4_EXECUTION_LINEAGE_MIGRATION_FAILED:V4_ACTIVE_REBIND_ACCOUNT_LOCK_BUSY"
        mismatch = "V4_EXECUTION_LINEAGE_MIGRATION_FAILED:V4_ACTIVE_REBIND_POSITION_MISMATCH:a"
        for reason, states, expected in (
            (mismatch, [({}, b"old"), ({}, b"old")], "V4_ACTIVE_REBIND_POSITION_MISMATCH"),
            (busy, [({}, b"old"), ({}, b"old"), ({}, b"changed")], "V4_REPAIR_LINEAGE_STATE_CHANGED"),
        ):
            with (self.subTest(reason=reason),
                patch.object(mod, "quiescent", return_value=True),
                patch.object(mod, "read_known_file", side_effect=states),
                patch.object(mod.gate, "_migrate_v4_execution_lineage_if_needed",
                             side_effect=ValueError(reason)) as migrate,
                patch.object(mod.time, "sleep") as wait,
            ):
                with self.assertRaisesRegex(ValueError, expected):
                    mod.migrate_lineage(Mock())
                migrate.assert_called_once()
                wait.assert_not_called()

    def test_dd_wait_keeps_the_current_dd_check_and_shared_safety(self):
        obj = object.__new__(mod.Repair)
        obj.boot_raw = b"prior boot"
        obj.boot = {}
        obj.peers = {}
        obj.states = {}
        with (patch.object(mod, "immutable_bytes", return_value=obj.boot_raw),
              patch.object(mod.boot, "verify_shared") as shared,
              patch.object(mod.boot, "verify_units", return_value={}),
              patch.object(mod.admission.capacity, "verify_reservation_off"),
              patch.object(mod.gate, "_wait_for_live_dd_observer") as wait,
              patch.object(mod.gate, "_validate_live_dd_observer",
                           side_effect=ValueError("LIVE_DD_LEDGER_NOT_RECONCILED")) as validate):
            with self.assertRaisesRegex(ValueError, "LIVE_DD_LEDGER_NOT_RECONCILED"):
                obj.confirm_safety(wait_for_dd=True)
            wait.assert_called_once_with(mod.SOURCE, "V4")
            validate.assert_called_once_with(mod.SOURCE, "V4")
            shared.assert_called_once_with(obj.boot)
            wait.reset_mock()
            with self.assertRaisesRegex(ValueError, "LIVE_DD_LEDGER_NOT_RECONCILED"):
                obj.confirm_safety()
            wait.assert_not_called()

@unittest.skipUnless(sys.platform != "win32", "SSH pipe selectors require POSIX")
class V4RepairTransportTests(unittest.TestCase):
    def fake_root(self, events):
        program = """
import json
import sys
for event in json.loads(sys.argv[1]):
    print(json.dumps(event), flush=True)
    if event["status"] == "V4_REPAIR_READY_FOR_FRESH_SIGNATURE":
        if sys.stdin.readline().strip() != "first":
            sys.exit(4)
        if sys.stdin.readline().strip() != "second":
            sys.exit(5)
"""
        return [sys.executable, "-u", "-c", program, json.dumps(events)]

    def test_idle_reconciliation_progress_keeps_both_signatures_and_final_receipt(self):
        import disdex_v4_budget_repair_action as action
        from unittest.mock import Mock

        source = action.V4_IDLE_STALE_RECOVERY
        progress = {"status": "V4_IDLE_FALSE_OWNERSHIP_REVIEW_RECONCILED", **action.COUNTERS}
        ready = {"status": "V4_REPAIR_READY_FOR_FRESH_SIGNATURE", "sourceSha": source, "cycles": [11, 12, 13]}
        final = {"status": "V4_REPAIR_COMMITTED", "sourceSha": source, "cycles": [11, 12, 13],
                 "pid": 123, "ordersEnabled": True, **action.COUNTERS}
        sign = Mock(side_effect=["first", "second"])
        outcome = action.run_root(self.fake_root([progress, ready, final]), "execute", sign, source=source)
        self.assertEqual(outcome, final)
        self.assertEqual(sign.call_count, 2)

    def test_progress_never_substitutes_for_a_commit_or_allows_mutation(self):
        import disdex_v4_budget_repair_action as action
        from unittest.mock import Mock

        source = action.V4_IDLE_STALE_RECOVERY
        progress = {"status": "V4_IDLE_FALSE_OWNERSHIP_REVIEW_RECONCILED", **action.COUNTERS}
        for events, error in (([progress], "ROOT_TRANSACTION_FAILED"),
                              ([{**progress, "ordersSent": 1}], "IDLE_REVIEW_RESPONSE_INVALID"),
                              ([progress, progress], "IDLE_REVIEW_RESPONSE_INVALID"),
                              ([{"status": "UNRECOGNIZED"}], "RESPONSE_INVALID")):
            with self.subTest(error=error), self.assertRaisesRegex(ValueError, error):
                action.run_root(self.fake_root(events), "execute", Mock(return_value="first"), source=source)

if __name__ == "__main__":
    unittest.main()
