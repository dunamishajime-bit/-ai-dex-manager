import copy
import json
from pathlib import Path, PurePosixPath
import sys
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts/ops/deploy"))
import disdex_v4_individual_order_commit as commit


class V4IndividualCommitTest(unittest.TestCase):
    def setUp(self):
        self.old = [{"runner": row["runner"], "sourceSha": row["sourceSha"], "planSha256": row["planSha256"]}
                    for row in commit.gate.BUNDLE_ENTRIES]
        self.new = [{**row, "sourceSha": commit.RUNTIME, "planSha256": "d" * 64}
                    if row["runner"] == commit.RUNNER else row.copy() for row in self.old]
        self.bundle = {"scope": "STABLE4_SCOPED_RUNNERS", "sourceSha": commit.RUNTIME,
                       "ordersEnabled": True, "schema": "STABLE4_RUNNER_BUNDLE_MANIFEST_V1",
                       "operation": "STABLE4_RUNNERS_SCOPED_ORDER_ENABLE_BUNDLE",
                       "safety": {"globalHold": "must_remain_active", "residentStop": "preserve",
                                  "h48": "separate_exact_scope"}, "runners": self.new}

    def test_activation_commits_one_changed_runner(self):
        plan = {"bundlePlanSha256": "b" * 64, "runnerPlanSha256": "d" * 64,
                "killSwitchSha256": "e" * 64}
        before = copy.deepcopy(self.old)
        members = commit.bound_members(self.bundle, self.old, plan)
        self.assertEqual(members, self.new)
        self.assertEqual(self.old, before)
        for name in ("QUALITY102_CAUSAL_V1", "FET_BRK48_RESIDUAL", "V12_V4"):
            changed = copy.deepcopy(self.bundle)
            next(row for row in changed["runners"] if row["runner"] == name)["sourceSha"] = "f" * 40
            with self.assertRaisesRegex(ValueError, "V4_ORDER_BUNDLE_MEMBER_MISMATCH"):
                commit.bound_members(changed, self.old, plan)

    def test_v4_needs_a_real_healthy_cycle_before_commit(self):
        self.assertTrue(commit.valid_ready_tick({"status": "no-change", "reason": "V4_NO_SIGNAL"}))
        for status in ("manual-review", "locked", "blocked", "failed"):
            self.assertFalse(commit.valid_ready_tick({"status": status, "reason": "SOME_BLOCKER"}))

    def test_commit_checks_the_staged_environment_instead_of_the_monitor_entrypoint(self):
        certified = "V12_V4_OPERATION_MODE=CERTIFIED V12_V4_ORDERS_ENABLED=true"
        with (patch.object(commit.gate, "_service_property", return_value=certified) as systemd,
              patch.object(commit.monitor, "verify_environment") as monitor):
            commit.validate_service_phase("v4.service", "commit")
            monitor.assert_not_called()
            commit.validate_service_phase("v4.service", "warmup")
            monitor.assert_called_once_with("v4.service", commit.RUNNER)
            systemd.return_value = "V12_V4_OPERATION_MODE=MONITOR_ONLY V12_V4_ORDERS_ENABLED=false"
            with self.assertRaisesRegex(ValueError, "V4_COMMIT_STAGED_ENVIRONMENT_MISMATCH"):
                commit.validate_service_phase("v4.service", "commit")

    def test_commit_requires_distinct_fresh_cycles_from_same_writer(self):
        now = 1_800_000_000_000
        process = {"activeState": "active", "subState": "running", "pid": 321, "nRestarts": 0}
        receipt = {"pid": 321, "nRestarts": 0, "startedAt": now-180_000,
                   "observedAt": now-500, "runId": "12", "cycles": [
                       {"lastTickAt": now-145_000}, {"lastTickAt": now-75_000}, {"lastTickAt": now-2_000},
                   ]}
        commit.validate_warmed_process(receipt, process, "13", now)
        for change in ({"runId": "13"}, {"pid": 322}, {"observedAt": now-300_001},
                       {"cycles": receipt["cycles"][:2]}, {"cycles": [receipt["cycles"][0]] * 3}):
            with self.subTest(change=change):
                with self.assertRaisesRegex(ValueError, "V4_WARMUP_PROOF_INVALID"):
                    commit.validate_warmed_process({**receipt, **change}, process, "13", now)

    def test_expired_proof_requires_a_new_actual_cycle_and_same_continuous_process(self):
        now = 1_800_000_000_000
        process = {"activeState": "active", "subState": "running", "pid": 321, "nRestarts": 0}
        prior = [{"lastTickAt": now - offset} for offset in (990_000, 760_000, 540_000)]
        receipt = {"pid": 321, "nRestarts": 0, "runId": "12", "startedAt": now - 1_100_000,
                   "observedAt": now - 530_000, "cycles": prior}
        fresh = {"lastTickAt": now - 24_000}
        started = now - 1_020_000
        cycles = commit.revalidate_warmed_cycles(receipt, process, "13", now, fresh, started)
        self.assertEqual(cycles, prior[-2:] + [fresh])
        for tick, timestamp in ((prior[-1], started), ({"lastTickAt": now - 150_001}, started),
                                (fresh, now - 42_000)):
            with self.assertRaisesRegex(ValueError, "V4_WARMUP_NEW_CYCLE_NOT_PROVEN"):
                commit.revalidate_warmed_cycles(receipt, process, "13", now, tick, timestamp)
        with self.assertRaisesRegex(ValueError, "V4_WARMUP_PROOF_INVALID"):
            commit.revalidate_warmed_cycles(receipt, {**process, "nRestarts": 1}, "13", now, fresh, started)

    def test_commit_revalidates_then_publishes_only_the_matching_permit(self):
        now = 1_800_000_000_000
        root = Path("/v4-staged-commit-fixture")
        ready, activation = root / "ready.json", root / "active.json"
        locations = {key: root / key for key in commit.WARMUP_ARTIFACTS}
        permit = {"sourceSha": commit.RUNTIME, "ordersEnabled": True}
        raws = {path: key.encode() for key, path in locations.items()}
        raws[locations["permit"]] = commit.gate.canonical(permit)
        hashes = {key: commit.digest(raws[path]) for key, path in locations.items()}
        old_cycles = [{"lastTickAt": now - offset} for offset in (990_000, 760_000, 540_000)]
        ready_proof = {"schema": "disdex-v4-preactivation-evidence/v1", "sourceSha": commit.RUNTIME,
                       "pid": 321, "nRestarts": 0, "runId": "12", "startedAt": now - 1_100_000,
                       "observedAt": now - 530_000, "cycles": old_cycles, "artifacts": hashes,
                       "control": "source", "campaignSha": "campaign", "bundlePlanSha256": "b" * 64}
        raws[ready] = json.dumps(ready_proof).encode()
        snapshot = {"activeState": "active", "subState": "running", "pid": 321, "nRestarts": 0}
        tick = {"lastTickAt": now - 24_000}
        raw_tick = {"status": "observing", "reason": "NO_NATIVE_ENTRY_CANDIDATES",
                    "newOrdersAllowed": False, "tickCompletedAt": tick["lastTickAt"]}
        plan = {"bundlePlanSha256": "b" * 64}
        with (patch.object(commit, "read_trusted", side_effect=lambda path, _limit: raws[path]),
              patch.object(commit.gate, "_service_runtime_snapshot", return_value=snapshot),
              patch.object(commit.gate, "_now_ms", return_value=now),
              patch.object(commit.monitor, "verify_running_gross_env"),
              patch.object(commit, "validate_running_hold_path"),
              patch.object(commit.gate, "_namespace_hash", return_value=hashes["overlay_source"]),
              patch.object(commit.gate, "_read_bundle_live_tick", return_value=tick),
              patch.object(commit.monitor, "read_json", return_value=raw_tick),
              patch.object(commit.gate, "_service_property", return_value="980000000"),
              patch.object(commit.time, "monotonic_ns", return_value=2_000_000_000_000),
              patch.object(commit, "publish_activation", return_value={"ordersEnabled": True}) as publish):
            result = commit.commit_warmed_order(ready, activation, locations, "v4.service", plan, self.new,
                                                "source", "campaign", "13", {})
            self.assertTrue(result["ordersEnabled"])
            self.assertEqual(publish.call_args.args[4], permit)
            self.assertEqual(publish.call_args.args[-1], old_cycles[-2:] + [tick])
            raw_tick["newOrdersAllowed"] = True
            publish.reset_mock()
            with self.assertRaisesRegex(ValueError, "V4_WARMUP_CURRENT_TICK_NOT_PROVEN"):
                commit.commit_warmed_order(ready, activation, locations, "v4.service", plan, self.new,
                                           "source", "campaign", "13", {})
            publish.assert_not_called()

    def test_only_the_expired_v4_futures_lock_without_reservations_can_be_recovered(self):
        lock = {"schema": "disdex-account-lock/v1", "accountScope": "ASTER_FUTURES",
                "ownerId": "V12_V4_RUNNER", "expiresAt": 1000, "reservations": []}
        self.assertTrue(commit.is_expired_v4_lock(lock, 1001))
        for change in ({"expiresAt": 1200}, {"ownerId": "OTHER"}, {"reservations": [{}]}, {"accountScope": "ASTER_SPOT"}):
            with self.subTest(change=change):
                self.assertFalse(commit.is_expired_v4_lock({**lock, **change}, 1001))

    def test_signed_lease_recovery_returns_to_monitor_even_when_reconciliation_fails(self):
        plan = {"killSwitchSha256": "e" * 64}
        release, unit = Path("/v4-release"), "v4.service"
        signed = {"expiresAt": 2}
        with (patch.object(commit.gate, "_now_ms", return_value=1001),
              patch.object(commit.monitor, "unit_active", return_value=False),
              patch.object(commit, "recover_previous_v4_lock", return_value=True) as recover,
              patch.object(commit.gate, "systemctl") as systemctl,
              patch.object(commit.gate, "_validate_service_before"),
              patch.object(commit.gate, "_read_hold_for_source", return_value=({}, b"", "e" * 64))):
            result = commit.restore_monitor_after_lease_recovery(plan, release, unit, "123", signed)
            self.assertEqual(result["status"], "V4_EXPIRED_LEASE_RECOVERED_NO_AUTHORITY")
            self.assertFalse(result["ordersEnabled"])
            recover.assert_called_once_with(release, unit, "123")
            systemctl.assert_called_once_with("start", unit)
            systemctl.reset_mock()
            recover.side_effect = ValueError("SIGNED_GET_FAILED")
            with self.assertRaisesRegex(ValueError, "SIGNED_GET_FAILED"):
                commit.restore_monitor_after_lease_recovery(plan, release, unit, "123", signed)
            systemctl.assert_called_once_with("start", unit)

    def test_cancelled_attempt_cannot_be_released_with_staged_or_active_authority(self):
        plan = {"bundlePlanSha256": "b" * 64, "killSwitchSha256": "e" * 64}
        root = Path("/v4-reconcile-fixture")
        keys = ("receipt", "v96_overlay", *commit.WARMUP_ARTIFACTS)
        locations = {key: root / key for key in keys}
        locations.update(unit="v4.service", release=root)
        staged = set()
        with (patch.object(commit, "TRANSACTIONS", root), patch.object(commit.gate, "PERMIT_ROOT", root),
              patch.object(commit.gate, "_permit_locations", return_value=locations),
              patch.object(commit, "claim") as claim,
              patch.object(commit.gate, "_validate_service_before"),
              patch.object(commit.gate, "_read_hold_for_source", return_value=({}, b"", "e" * 64)),
              patch.object(Path, "exists", lambda path: path in staged)):
            result = commit.verify_cancelled_warmup_rollback(plan, "source", "campaign", "123")
            self.assertEqual(result["status"], "V4_CANCELLED_WARMUP_ROLLED_BACK")
            self.assertFalse(result["ordersEnabled"])
            claim.assert_called_with("source", "campaign", "123", True, expired=True)
            marker = root / "bundles" / (plan["bundlePlanSha256"] + ".active.json")
            for path in (locations["permit"], locations["dropin"], marker):
                staged.add(path)
                with self.assertRaisesRegex(ValueError, "V4_CANCELLED_WARMUP_ROLLBACK_NOT_PROVEN"):
                    commit.verify_cancelled_warmup_rollback(plan, "source", "campaign", "123")
                staged.remove(path)

    def test_order_launcher_reapplies_the_complete_adopted_gross_contract(self):
        locations = {"overlay_source": Path("/overlay/common.ts"), "common": Path("/live/common.ts"),
                     "env": Path("/live/v4.env")}
        service = f"disdex-v12-v4@{commit.RUNTIME}.service"
        expected = commit.monitor.adopted_gross_env(commit.RUNNER)
        with patch.object(commit.gate, "RELEASE_ROOT", PurePosixPath("/home/deploy/disdex-trading/releases")):
            raw = commit.build_activation_dropin(service, locations).decode()
        launch = next(line for line in raw.splitlines() if line.startswith("ExecStart=/bin/sh "))
        for key, value in expected.items():
            self.assertIn(f"{key}={value}", launch)
        self.assertIn("V12_V4_ORDERS_ENABLED=true", launch)
        self.assertIn(f"BindReadOnlyPaths={commit.gate.H48_RUNTIME_EVIDENCE_ROOT}:{commit.gate.H48_PRIVATE_EVIDENCE_ROOT}", raw)
        self.assertIn("DISDEX_SHARED_KILL_SWITCH_FILE=/var/lib/disdex/shared/kill-switch.json", launch)

    def test_staged_v4_hold_uses_the_exact_error_handled_before_entry(self):
        base = b"""export class SharedKillSwitchActiveError extends Error {}
export async function assertSharedKillSwitchAllowsNewEntry(env: NodeJS.ProcessEnv = process.env) {
  return await readSharedKillSwitch(env);
}
"""
        overlay = commit.gate.build_common_kill_switch_overlay(
            base, runner=commit.RUNNER, permit_module_path="/etc/disdex/verified-permit.ts").decode()
        self.assertIn("if (state.active && !scopedPermit) throw new SharedKillSwitchActiveError", overlay)
        self.assertIn("await hasValidRunnerOrderPermit", overlay)

    def test_root_requires_the_active_exact_claim_during_order_commit(self):
        now = 1_800_000_000_000
        goal = {"kind": "RESTORE_RUNNER_LIVE", "operation": commit.OPERATION,
                "scope": commit.RUNNER, "subject": commit.RUNNER, "ordersEnabled": True}
        lease = {"candidateSha": "a" * 40, "planSha256": "b" * 64,
                 "runId": "123", "ordersEnabled": True, "claimedAt": now - 2_000}
        row = {"id": commit.GOAL, "goal": goal, "status": "DISPATCHED", "goalActiveClaim": lease}

        with patch.object(commit, "read_trusted") as read, patch.object(commit.gate, "_now_ms", return_value=now):
            read.return_value = json.dumps([row]).encode()
            commit.claim("a" * 40, "b" * 64, "123", True)
            with self.assertRaisesRegex(ValueError, "V4_ORDER_OWNER_CLAIM_CHANGED"):
                commit.claim("a" * 40, "b" * 64, "123", True, expired=True)
            expired = {**lease, "claimedAt": now - 300_001}
            read.return_value = json.dumps([{**row, "goalActiveClaim": expired}]).encode()
            commit.claim("a" * 40, "b" * 64, "123", True, expired=True)
            read.return_value = json.dumps([row]).encode()
            with self.assertRaisesRegex(ValueError, "V4_ORDER_OWNER_GOAL_NOT_APPROVED"):
                commit.claim("a" * 40, "b" * 64, "123", False)
            for change in ({"runId": "124"}, {"ordersEnabled": False}, {"claimedAt": now - 300_001}):
                read.return_value = json.dumps([{**row, "goalActiveClaim": {**lease, **change}}]).encode()
                with self.assertRaisesRegex(ValueError, "V4_ORDER_OWNER_CLAIM_CHANGED"):
                    commit.claim("a" * 40, "b" * 64, "123", True)

            read.return_value = json.dumps([{**row, "status": "APPROVED", "goalActiveClaim": None}]).encode()
            commit.claim("a" * 40, "b" * 64, "123", False)
            with self.assertRaisesRegex(ValueError, "V4_ORDER_OWNER_GOAL_NOT_APPROVED"):
                commit.claim("a" * 40, "b" * 64, "123", True)
