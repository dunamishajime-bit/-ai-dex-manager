"""Unit tests for the fail-closed Runner-scoped order-enable transaction."""
import hashlib
import json
import os
from pathlib import Path
import stat
import tempfile
import unittest
from unittest import mock

from scripts.ops.deploy import disdex_runner_scoped_order_enable as gate


SOURCE = "1657e173d250ad58f53e62f7bb0a3428fb405496"
PLAN = "a" * 64
APPROVAL_ID = "5ad3c5a3-0833-4d27-bd05-f057ca434efa"
RUN_ID = "44330000001"
NOW = 1_800_000_000_000


def approval(status="REDEEMED", run_id=RUN_ID):
    return {
        "id": APPROVAL_ID,
        "operation": "PENGU_V8_SCOPED_ORDER_ENABLE",
        "scope": "PENGU_V8",
        "targetSha": SOURCE,
        "planSha256": PLAN,
        "requestActor": "dunamishajime-bit",
        "ordersEnabled": True,
        "status": status,
        "redeemedByRunId": run_id,
        "createdAt": NOW - 20_000,
        "approvedAt": NOW - 10_000,
        "redeemedAt": NOW - 5_000,
        "requestExpiresAt": NOW + 1_000,
    }


def hold():
    return {
        "active": True,
        "action": "HOLD_PROTECTED",
        "scope": "GLOBAL",
        "operator": "disdex-stable4-formal-owner-hold",
        "strategyId": "STABLE4_H48_CUTOVER",
        "reason": "STABLE4_RESEARCH_ROLLOUT:e0e4f1d8f22b62e9410188ef6e590a20e31f760f",
    }


class RunnerScopedOrderEnableTests(unittest.TestCase):
    def test_runner_specs_exclude_hype_and_full_project(self):
        self.assertEqual(set(gate.RUNNER_SPECS), {
            "V12_V4", "PENGU_V8", "QUALITY102_CAUSAL_V1", "V52",
            "FET_BRK48_RESIDUAL", "IDLE_PRIORITY_SHORT",
        })
        for runner, spec in gate.RUNNER_SPECS.items():
            self.assertEqual(spec["scope"], runner)
            self.assertEqual(spec["operation"], runner + "_SCOPED_ORDER_ENABLE")

    def test_exact_redeemed_approval_is_required(self):
        self.assertEqual(
            gate.validate_approval_record(approval(), runner="PENGU_V8",
                                          source_sha=SOURCE, plan_sha256=PLAN,
                                          scope="PENGU_V8", operation="PENGU_V8_SCOPED_ORDER_ENABLE",
                                          approval_id=APPROVAL_ID, run_id=RUN_ID, now_ms=NOW)["id"],
            APPROVAL_ID,
        )
        for diff in ({"scope": "FULL_PROJECT"}, {"ordersEnabled": False}, {"status": "APPROVED"}):
            row = approval()
            row.update(diff)
            with self.assertRaises(ValueError):
                gate.validate_approval_record(row, runner="PENGU_V8", source_sha=SOURCE,
                                              plan_sha256=PLAN, scope="PENGU_V8",
                                              operation="PENGU_V8_SCOPED_ORDER_ENABLE",
                                              approval_id=APPROVAL_ID, run_id=RUN_ID, now_ms=NOW)

    def test_permit_is_runner_bound_and_zero_mutation(self):
        raw = json.dumps(hold(), sort_keys=True, separators=(",", ":")).encode()
        digest = hashlib.sha256(raw).hexdigest()
        row = gate.build_runner_permit(
            approval_record=approval(), runner="PENGU_V8", source_sha=SOURCE,
            plan_sha256=PLAN, scope="PENGU_V8", operation="PENGU_V8_SCOPED_ORDER_ENABLE",
            kill_switch=hold(), kill_switch_sha256=digest, nonce_sha256="c" * 64,
            issued_at=NOW, expires_at=NOW + 86_400_000,
        )
        self.assertEqual(row["runner"], "PENGU_V8")
        self.assertTrue(row["ordersEnabled"])
        self.assertEqual((row["ordersSent"], row["cancelsSent"], row["positionChangesSent"]), (0, 0, 0))
        with self.assertRaises(ValueError):
            gate.validate_runner_permit({**row, "runner": "V52"}, runner="PENGU_V8",
                                        source_sha=SOURCE, plan_sha256=PLAN,
                                        scope="PENGU_V8", operation="PENGU_V8_SCOPED_ORDER_ENABLE",
                                        approval_id=APPROVAL_ID, kill_switch=hold(),
                                        kill_switch_sha256=digest, now_ms=NOW + 1)

    def test_common_kill_switch_overlay_is_scoped_and_preserves_hold(self):
        base = (b'import { readFile } from "node:fs/promises";\n'
                b'export async function assertSharedKillSwitchAllowsNewEntry(env: NodeJS.ProcessEnv = process.env) {\n'
                b'    const state = await readSharedKillSwitch(env);\n'
                b'    if (state.active) throw new Error(`SHARED_KILL_SWITCH_ACTIVE:${state.reason || "UNSPECIFIED"}`);\n'
                b'    return state;\n'
                b'}\n')
        patched = gate.build_common_kill_switch_overlay(
            base, runner="PENGU_V8", permit_module_path="/overlay/runner-order-permit.ts"
        ).decode()
        self.assertIn("hasValidRunnerOrderPermit", patched)
        self.assertIn('runner: "PENGU_V8"', patched)
        self.assertIn('scope: "PENGU_V8"', patched)
        self.assertIn('operation: "PENGU_V8_SCOPED_ORDER_ENABLE"', patched)
        self.assertIn("SHARED_KILL_SWITCH_ACTIVE", patched)

    def test_common_kill_switch_overlay_replaces_function_with_object_parameter(self):
        base = (b'import { readFile } from "node:fs/promises";\n'
                b'export async function assertSharedKillSwitchAllowsNewEntry(\n'
                b'    env: NodeJS.ProcessEnv = process.env,\n'
                b'    options: { consumer?: SharedKillSwitchConsumer } = {},\n'
                b') {\n'
                b'    const state = await readSharedKillSwitch(env);\n'
                b'    if (state.active) throw new Error("SHARED_KILL_SWITCH_ACTIVE");\n'
                b'    return state;\n'
                b'}\n')
        patched = gate.build_common_kill_switch_overlay(
            base, runner="FET_BRK48_RESIDUAL", permit_module_path="/overlay/runner-order-permit.ts"
        ).decode()
        self.assertEqual(patched.count("export async function assertSharedKillSwitchAllowsNewEntry"), 1)
        self.assertNotIn("} = {},\n)", patched)
        self.assertIn('runner: "FET_BRK48_RESIDUAL"', patched)

    def test_release_marker_is_normalized_without_content_change(self):
        with tempfile.TemporaryDirectory() as temp_dir:
            path = os.path.join(temp_dir, ".disdex-release-sha")
            original = b"e0e4f1d8f22b62e9410188ef6e590a20e31f760f\\n"
            with open(path, "wb") as handle:
                handle.write(original)
            os.chmod(path, 0o644)

            gate.normalize_release_marker_permissions(path)

            with open(path, "rb") as handle:
                self.assertEqual(handle.read(), original)
            self.assertEqual(stat.S_IMODE(os.stat(path).st_mode) & 0o222, 0)

    def test_release_root_layout_allows_deploy_owned_non_group_writable_parent(self):
        path = Path("/home/deploy/disdex-trading/releases")
        fake_stat = mock.Mock(st_mode=stat.S_IFDIR | 0o755, st_uid=1000, st_gid=1000)
        with mock.patch.object(gate.Path, "lstat", return_value=fake_stat):
            gate.trusted_release_root(path)

    def test_release_directory_normalization_chowns_non_root_directory(self):
        with tempfile.TemporaryDirectory() as temp_dir:
            path = Path(temp_dir) / "release"
            path.mkdir()
            os.chmod(path, 0o755)
            fake_stat = mock.Mock(st_mode=stat.S_IFDIR | 0o755, st_uid=1000, st_gid=1000)
            with mock.patch.object(gate.Path, "lstat", return_value=fake_stat):
                with mock.patch.object(gate.os, "chown") as chown:
                    gate.normalize_release_directory_permissions(path)

            if os.name != "nt":
                chown.assert_called_once_with(path, 0, 0)
            self.assertEqual(stat.S_IMODE(os.stat(path).st_mode) & 0o222, 0)

    def test_release_marker_normalization_chowns_non_root_marker(self):
        with tempfile.TemporaryDirectory() as temp_dir:
            path = os.path.join(temp_dir, ".disdex-release-sha")
            original = b"e0e4f1d8f22b62e9410188ef6e590a20e31f760f\\n"
            with open(path, "wb") as handle:
                handle.write(original)
            os.chmod(path, 0o644)

            fake_stat = mock.Mock(st_mode=stat.S_IFREG | 0o644, st_uid=1000, st_gid=1000)
            with mock.patch.object(gate.Path, "lstat", return_value=fake_stat):
                with mock.patch.object(gate.os, "chown") as chown:
                    gate.normalize_release_marker_permissions(path)

            if os.name != "nt":
                chown.assert_called_once_with(Path(path), 0, 0)
            with open(path, "rb") as handle:
                self.assertEqual(handle.read(), original)

    def test_candidate_common_module_is_normalized_read_only_without_content_change(self):
        with tempfile.TemporaryDirectory() as temp_dir:
            path = os.path.join(temp_dir, "disdex-shared-kill-switch.ts")
            original = b"export const unchanged = true;\n"
            with open(path, "wb") as handle:
                handle.write(original)
            os.chmod(path, 0o644)

            gate.normalize_common_module_permissions(path)

            with open(path, "rb") as handle:
                self.assertEqual(handle.read(), original)
            self.assertEqual(stat.S_IMODE(os.stat(path).st_mode) & 0o222, 0)



class RunnerRestartRecoveryTests(unittest.TestCase):
    def test_transient_restart_failure_is_accepted_only_after_stable_new_pid(self):
        completed = mock.Mock(returncode=2, stdout="", stderr="transient operator readiness")
        with mock.patch.object(gate.subprocess, "run", return_value=completed) as run, \
             mock.patch.object(gate, "_wait_service_stable", return_value=4321) as wait:
            self.assertEqual(
                gate._restart_service_and_wait("candidate.service", previous_pid=1234, timeout=30),
                4321,
            )
        run.assert_called_once_with(
            ["systemctl", "restart", "candidate.service"],
            capture_output=True,
            text=True,
            timeout=40,
        )
        wait.assert_called_once_with("candidate.service", 1234, timeout=30)

    def test_restart_failure_still_fails_closed_when_service_never_stabilizes(self):
        completed = mock.Mock(returncode=2, stdout="", stderr="persistent failure")
        with mock.patch.object(gate.subprocess, "run", return_value=completed), \
             mock.patch.object(gate, "_wait_service_stable", side_effect=RuntimeError("RUNNER_RESTART_NOT_STABLE")):
            with self.assertRaisesRegex(RuntimeError, "SYSTEMD_FAILED:restart:candidate.service"):
                gate._restart_service_and_wait("candidate.service", previous_pid=1234, timeout=30)


class PersistentLineagePreparationTests(unittest.TestCase):
    def test_idle_aster_502_review_is_recovered_only_for_flat_state(self):
        with tempfile.TemporaryDirectory() as temp_dir:
            path = Path(temp_dir) / "idle-state.json"
            source = "a" * 40
            target = "b" * 40
            path.write_text(json.dumps({
                "schema": "disdex-idle-priority-state/v2",
                "runtimeSha": source,
                "positions": [],
                "pending": None,
                "manualReview": "IDLE_RUNNER_FAIL_CLOSED:Aster HTTP 502",
            }), encoding="utf-8")

            result = gate._recover_idle_flat_review(path, source, target)

            updated = json.loads(path.read_text(encoding="utf-8"))
            self.assertEqual(result["status"], "IDLE_FLAT_REVIEW_RECOVERY_PASS")
            self.assertIsNone(updated["manualReview"])
            self.assertEqual(updated["runtimeSha"], source)
            self.assertEqual(updated["positions"], [])
            self.assertIsNone(updated["pending"])
            self.assertEqual(updated["lastDecision"]["reason"], "IDLE_BENIGN_ASTER_HTTP_502_RECOVERY")
            self.assertTrue(Path(result["backupPath"]).is_file())

    def test_idle_unknown_review_remains_fail_closed(self):
        with tempfile.TemporaryDirectory() as temp_dir:
            path = Path(temp_dir) / "idle-state.json"
            source = "a" * 40
            target = "b" * 40
            path.write_text(json.dumps({
                "schema": "disdex-idle-priority-state/v2",
                "runtimeSha": source,
                "positions": [],
                "pending": None,
                "manualReview": "IDLE_RUNNER_FAIL_CLOSED:unexpected-review",
            }), encoding="utf-8")

            with self.assertRaisesRegex(ValueError, "IDLE_STATE_REVIEW_NOT_BENIGN"):
                gate._recover_idle_flat_review(path, source, target)

    def test_idle_lineage_preparation_recovers_review_before_sha_migration(self):
        with tempfile.TemporaryDirectory() as temp_dir:
            root = Path(temp_dir)
            state_path = root / "idle-state.json"
            source = "a" * 40
            target = "b" * 40
            state_path.write_text(json.dumps({
                "schema": "disdex-idle-priority-state/v2",
                "runtimeSha": source,
                "positions": [],
                "pending": None,
                "manualReview": "IDLE_RUNNER_FAIL_CLOSED:Aster HTTP 502",
            }), encoding="utf-8")
            state = {
                "runner": "IDLE_PRIORITY_SHORT",
                "sourceSha": target,
                "unit": "disdex-idle-priority-short@" + target + ".service",
                "pid": 1234,
                "locations": {"release": root / "release"},
            }
            with mock.patch.object(gate, "IDLE_EXECUTION_STATE", state_path), \
                 mock.patch.object(gate, "IDLE_RESIDUAL_STATE", root / "residual-state.json"), \
                 mock.patch.object(gate, "systemctl") as systemctl, \
                 mock.patch.object(gate, "_service_property", return_value="0"), \
                 mock.patch.object(gate, "_safe_flat_get", return_value={"positions": 0, "orders": 0}), \
                 mock.patch.object(gate, "_run_release_tsx", return_value={
                     "script": "scripts/disdex-idle-priority-short-state-migrate.ts",
                     "status": "IDLE_STATE_SHA_MIGRATE_PASS",
                 }) as migrate:
                previous_pid, rows = gate._prepare_runner_state_lineage(state)

            self.assertEqual(previous_pid, 1234)
            self.assertEqual(rows[0]["status"], "IDLE_FLAT_REVIEW_RECOVERY_PASS")
            self.assertEqual(rows[1]["status"], "IDLE_STATE_SHA_MIGRATE_PASS")
            migrate.assert_called_once()
            systemctl.assert_called_once_with("stop", state["unit"])

    def test_fet_lineage_migration_is_planned_before_restart_without_trade_mutation(self):
        target = "b" * 40
        with tempfile.TemporaryDirectory() as temp_dir:
            root = Path(temp_dir)
            state_path = root / "fet-state.json"
            state_path.write_text(json.dumps({
                "schema": "fet-brk48-residual-state/v1",
                "strategyId": "FET_BRK48_RESIDUAL",
                "runtimeCommitSha": "a" * 40,
                "position": None,
                "pending": None,
                "manualReview": None,
            }), encoding="utf-8")
            state = {
                "runner": "FET_BRK48_RESIDUAL",
                "sourceSha": target,
                "unit": "disdex-fet-brk48@" + target + ".service",
                "pid": 1234,
                "locations": {"release": root / "release"},
            }
            with mock.patch.object(gate, "FET_EXECUTION_STATE", state_path), \
                 mock.patch.object(gate, "systemctl") as systemctl, \
                 mock.patch.object(gate, "_service_property", return_value="0"), \
                 mock.patch.object(gate, "_safe_flat_get", return_value={"positions": 0, "orders": 0}), \
                 mock.patch.object(gate, "_migrate_flat_fet_state", return_value={
                     "script": "root-flat-fet-lineage-migration",
                     "status": "FET_FLAT_STATE_LINEAGE_MIGRATE_PASS",
                     "fromSha": "a" * 40,
                     "toSha": target,
                 }) as migrate:
                previous_pid, rows = gate._prepare_runner_state_lineage(state)

            self.assertEqual(previous_pid, 1234)
            self.assertEqual(rows[0]["status"], "FET_FLAT_STATE_LINEAGE_MIGRATE_PASS")
            self.assertEqual(migrate.call_args.args[2], "a" * 40)
            self.assertEqual(migrate.call_args.args[3], target)
            systemctl.assert_called_once_with("stop", state["unit"])

if __name__ == "__main__":
    unittest.main()
