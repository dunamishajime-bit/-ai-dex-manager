"""Non-production contracts for the six-Runner Owner approval bundle."""
import hashlib
import json
import os
import stat
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest import mock

from scripts.ops.deploy import disdex_runner_scoped_order_enable as gate
from scripts.ops.deploy import disdex_deployment_contract as contract


APPROVAL_ID = "5ad3c5a3-0833-4d27-bd05-f057ca434efa"
RUN_ID = "44330000001"
NOW = 1_800_000_000_000


def bundle_approval(status="REDEEMED", run_id=RUN_ID):
    return {
        "id": APPROVAL_ID,
        "operation": gate.BUNDLE_OPERATION,
        "scope": gate.BUNDLE_SCOPE,
        "targetSha": gate.BUNDLE_SOURCE_SHA,
        "planSha256": gate.BUNDLE_PLAN_SHA256,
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


class Stable4RunnerBundleTests(unittest.TestCase):
    def test_idle_residual_accepts_only_unchanged_state_from_the_attested_f7_migration(self):
        backup = {"schema": "disdex-idle-residual-long-state/v1",
                  "runtimeSha": gate.IDLE_PREVIOUS_RUNTIME_SHA, "position": None,
                  "pending": None, "manualReview": None, "updatedAt": NOW - 1000,
                  "failures": [{"code": "previous"}]}
        prior_raw = json.dumps(backup).encode()
        migrated = {**backup, "runtimeSha": gate.IDLE_RECENT_MONITOR_LINEAGE_SHA, "updatedAt": NOW}
        meta = SimpleNamespace(st_mode=stat.S_IFREG | 0o600, st_uid=0, st_size=len(prior_raw))
        stored = Path("/var/lib/disdex/idle-priority/residual-long-state.json")
        archive = stored.with_name(stored.name + ".before-" + gate.IDLE_RECENT_MONITOR_LINEAGE_SHA)
        for current, archive_digest, expected_error in (
            (migrated, hashlib.sha256(prior_raw).hexdigest(), None),
            ({**migrated, "failures": []}, hashlib.sha256(prior_raw).hexdigest(), "IDLE_STATE_LINEAGE_HISTORY_CHANGED"),
            (migrated, "f" * 64, "IDLE_RESIDUAL_PREDECESSOR_ARCHIVE_MISMATCH"),
        ):
            with (
                self.subTest(reason=expected_error),
                mock.patch.object(gate, "IDLE_RESIDUAL_LIVE_STATE_PATH", stored),
                mock.patch.object(gate, "IDLE_RESIDUAL_F7_ARCHIVE_SHA256", archive_digest, create=True),
                mock.patch.object(Path, "exists", return_value=True),
                mock.patch.object(Path, "lstat", return_value=meta),
                mock.patch.object(gate, "read_json",
                                  side_effect=lambda path: (backup, prior_raw) if path == archive
                                  else (current, json.dumps(current).encode())),
            ):
                if expected_error:
                    with self.assertRaisesRegex(ValueError, expected_error):
                        gate._read_idle_flat_lineage(gate.BUNDLE_SOURCE_SHA, residual=True)
                else:
                    actual, _ = gate._read_idle_flat_lineage(gate.BUNDLE_SOURCE_SHA, residual=True)
                    self.assertEqual(actual, current)

    def test_bundle_v4_evidence_probe_binds_the_bundle_and_child(self):
        with mock.patch.object(gate, "_validate_tsx_runtime_for_release", return_value=Path("tsx")), \
             mock.patch.object(gate.subprocess, "run", return_value=SimpleNamespace(
                 returncode=0, stdout="V4_LIVE_EVIDENCE_VALID\n", stderr="")) as run:
            gate._validate_v4_live_evidence(Path("release"), gate.BUNDLE_SOURCE_SHA, bundle=True)
        env = run.call_args.kwargs["env"]
        self.assertEqual(env["DISDEX_EXPECTED_V4_BUNDLE_PLAN_SHA256"], gate.BUNDLE_PLAN_SHA256)
        self.assertEqual(env["DISDEX_EXPECTED_V4_CHILD_PLAN_SHA256"], gate.PINNED_PLAN_BY_RUNNER["V12_V4"])
        self.assertIn("V4_SCOPED_CERTIFICATE_BUNDLE_BINDING_MISMATCH", run.call_args.args[0][-1])

    def setUp(self):
        # These tests render synthetic unit identities. The real manifest and
        # byte-digest checks run in test_stable4_v52_bridge_launch.py.
        self.enterContext(mock.patch.object(gate, "_verified_v52_bridge_sha256", return_value="a" * 64))

    def _runtime_test_overrides(self):
        def relaxed_dir(path, mode=None):
            st = path.lstat()
            gate.require(stat.S_ISDIR(st.st_mode) and not path.is_symlink(),
                         "TEST_DIR_INVALID")
            gate.require((st.st_mode & 0o022) == 0, "TEST_DIR_WRITABLE")
            if mode is not None:
                gate.require(stat.S_IMODE(st.st_mode) == mode, "TEST_DIR_MODE_INVALID")

        def relaxed_file(path, mode=None):
            st = path.lstat()
            gate.require(stat.S_ISREG(st.st_mode) and not path.is_symlink(),
                         "TEST_FILE_INVALID")
            gate.require((st.st_mode & 0o222) == 0, "TEST_FILE_WRITABLE")
            if mode is not None:
                gate.require(stat.S_IMODE(st.st_mode) == mode, "TEST_FILE_MODE_INVALID")
            return st

        def relaxed_component(path, label):
            st = path.lstat()
            if stat.S_ISLNK(st.st_mode):
                return
            gate.require(stat.S_ISDIR(st.st_mode) or stat.S_ISREG(st.st_mode),
                         "FET_STATE_MIGRATOR_RUNTIME_TYPE_INVALID:" + label)
            gate.require((st.st_mode & 0o022) == 0,
                         "FET_STATE_MIGRATOR_RUNTIME_WRITABLE:" + label)

        return mock.patch.multiple(
            gate,
            trusted_dir=relaxed_dir,
            root_immutable=relaxed_file,
            _trusted_runtime_component=relaxed_component,
        )
    def test_bundle_scope_is_allowed_by_owner_signature_contract(self):
        self.assertIn(gate.BUNDLE_SCOPE, contract.SCOPES)
        contract.validate_order_permission(gate.BUNDLE_SCOPE, True)

    def test_manifest_is_exactly_six_and_excludes_hype(self):
        self.assertEqual(len(gate.BUNDLE_ENTRIES), 6)
        self.assertEqual(
            [entry["runner"] for entry in gate.BUNDLE_ENTRIES],
            ["FET_BRK48_RESIDUAL", "IDLE_PRIORITY_SHORT", "PENGU_V8",
             "QUALITY102_CAUSAL_V1", "V12_V4", "V52"],
        )
        self.assertNotIn("HYPE_TREND_LONG", [entry["runner"] for entry in gate.BUNDLE_ENTRIES])
        self.assertTrue(all(entry["operation"] == entry["runner"] + "_SCOPED_ORDER_ENABLE"
                            for entry in gate.BUNDLE_ENTRIES))
        self.assertEqual(gate.BUNDLE_SOURCE_SHA, "faa64802b343fb8815f99293f9b4084c12cc9233")
        self.assertEqual(gate.BUNDLE_PLAN_SHA256,
                         "8b113f277bbbac6977b80befa7bbd5f5691bfa649e8e3172a36eea6b656f3c59")
        self.assertTrue(all(entry["sourceSha"] == gate.BUNDLE_SOURCE_SHA for entry in gate.BUNDLE_ENTRIES))
        self.assertTrue(all(entry["planSha256"] ==
                            "86e3aa7f3e3867647b4dd16a73afc7d1f92cb162004627e759ccfb725d1e7042"
                            for entry in gate.BUNDLE_ENTRIES))

    def test_idle_monitor_publishes_sha_bound_tick_from_real_cycle(self):
        source = Path("scripts/disdex-idle-priority-short-live-runner.ts").read_text(encoding="utf-8")
        self.assertIn('from "../lib/disdex-runner-tick-heartbeat"', source)
        self.assertIn('runnerId: "IDLE_PRIORITY_SHORT"', source)
        self.assertIn("serviceUnit:", source)
        self.assertIn("runtime.runtimeSha", source)
        self.assertIn("await publishMonitorTick(runtime, result, tickStartedAt);", source)
        self.assertIn("newOrdersAllowed: false", source)

    def test_idle_monitor_service_can_write_audited_health_tick_path(self):
        source = Path("scripts/ops/deploy/disdex_stable4_dd30_monitor_cutover.py").read_text(encoding="utf-8")
        self.assertIn("DISDEX_RUNNER_TICK_HEARTBEAT_ROOT=/var/lib/disdex/runner-health", source)
        self.assertIn("/var/lib/disdex/runner-health", source)

    def test_bundle_approval_is_single_exact_identity(self):
        row = gate.validate_bundle_approval_record(
            bundle_approval(), approval_id=APPROVAL_ID, run_id=RUN_ID, now_ms=NOW,
        )
        self.assertEqual(row["operation"], gate.BUNDLE_OPERATION)
        for diff in ({"scope": "FULL_PROJECT"}, {"ordersEnabled": False}, {"status": "APPROVED"}):
            bad = bundle_approval()
            bad.update(diff)
            with self.assertRaises(ValueError):
                gate.validate_bundle_approval_record(
                    bad, approval_id=APPROVAL_ID, run_id=RUN_ID, now_ms=NOW,
                )

    def test_child_permits_keep_runner_plan_and_zero_mutations(self):
        row = bundle_approval()
        entry = next(item for item in gate.BUNDLE_ENTRIES if item["runner"] == "PENGU_V8")
        raw = json.dumps(hold(), sort_keys=True, separators=(",", ":")).encode()
        digest = hashlib.sha256(raw).hexdigest()
        permit = gate.build_runner_permit(
            approval_record=row, runner=entry["runner"], source_sha=entry["sourceSha"],
            plan_sha256=entry["planSha256"], scope=entry["scope"], operation=entry["operation"],
            kill_switch=hold(), kill_switch_sha256=digest, nonce_sha256="c" * 64,
            issued_at=NOW, expires_at=NOW + 86_400_000,
        )
        self.assertEqual(permit["approvalId"], APPROVAL_ID)
        self.assertEqual(permit["planSha256"], entry["planSha256"])
        self.assertEqual((permit["ordersSent"], permit["cancelsSent"], permit["positionChangesSent"]), (0, 0, 0))

    def test_readiness_summary_blocks_without_approval_or_mutation_fields(self):
        rows = [
            {"runner": entry["runner"], "status": "READY"}
            for entry in gate.BUNDLE_ENTRIES
        ]
        rows[0]["status"] = "BLOCKED"
        rows[0]["reason"] = "RUNNER_UNIT_NOT_ACTIVE"
        result = gate._bundle_readiness_summary(rows)
        self.assertEqual(result["status"], "RUNNER_READINESS_PREFLIGHT_BLOCKED")
        self.assertEqual(result["blockedRunners"], [gate.BUNDLE_ENTRIES[0]["runner"]])
        self.assertEqual((result["ordersSent"], result["cancelsSent"], result["positionChangesSent"]), (0, 0, 0))
        self.assertNotIn("approvalId", result)
        self.assertNotIn("token", result)

    def test_flat_fet_lineage_migration_rejects_any_live_state(self):
        flat = {
            "schema": "fet-brk48-residual-state/v1",
            "strategyId": "FET_BRK48_RESIDUAL",
            "runtimeCommitSha": "8de75d21b838e495af70744f6381717ba5048292",
            "pending": None,
            "manualReview": None,
            "position": None,
            "activePositions": [],
        }
        gate._validate_flat_fet_state_for_lineage(
            flat,
            from_sha="8de75d21b838e495af70744f6381717ba5048292",
            to_sha=gate.BUNDLE_SOURCE_SHA,
        )
        for field, value in (("pending", {"id": "p"}), ("manualReview", "REVIEW"),
                             ("position", {"symbol": "FETUSDT"}),
                             ("activePositions", [{"symbol": "FETUSDT"}])):
            bad = dict(flat)
            bad[field] = value
            with self.assertRaises(ValueError):
                gate._validate_flat_fet_state_for_lineage(
                    bad,
                    from_sha="8de75d21b838e495af70744f6381717ba5048292",
                    to_sha=gate.BUNDLE_SOURCE_SHA,
                )

    def test_flat_fet_lineage_readback_accepts_same_target_sha(self):
        state = {
            "schema": "fet-brk48-residual-state/v1",
            "strategyId": "FET_BRK48_RESIDUAL",
            "runtimeCommitSha": gate.BUNDLE_SOURCE_SHA,
            "pending": None,
            "manualReview": None,
            "position": None,
            "activePositions": [],
        }
        gate._validate_flat_fet_state_for_lineage(
            state,
            from_sha=gate.BUNDLE_SOURCE_SHA,
            to_sha=gate.BUNDLE_SOURCE_SHA,
            require_change=False,
        )


    def test_readiness_metadata_allows_root_files_with_deploy_group_for_normalization(self):
        regular_readonly = stat.S_IFREG | 0o444
        marker = SimpleNamespace(st_mode=regular_readonly, st_uid=0, st_gid=1000)
        source = SimpleNamespace(st_mode=regular_readonly, st_uid=0, st_gid=1000)
        self.assertTrue(gate._candidate_metadata_requires_normalization(marker, source))

    def test_readiness_metadata_rejects_non_root_owner(self):
        regular_readonly = stat.S_IFREG | 0o444
        marker = SimpleNamespace(st_mode=regular_readonly, st_uid=1000, st_gid=1000)
        source = SimpleNamespace(st_mode=regular_readonly, st_uid=0, st_gid=0)
        with self.assertRaises(ValueError):
            gate._candidate_metadata_requires_normalization(marker, source)


    def test_baseline_runner_wiring_accepts_release_pin_before_overlay_gate(self):
        baseline = "ExecStartPre=/usr/bin/test -f /home/deploy/releases/e4/.disdex-release-sha\nExecStartPre=/usr/bin/grep -Fxq e4 /home/deploy/releases/e4/.disdex-release-sha"
        self.assertTrue(gate._baseline_runner_wiring_is_pinned(baseline))

    def test_baseline_runner_wiring_rejects_unpinned_unit(self):
        with self.assertRaises(ValueError):
            gate._baseline_runner_wiring_is_pinned("ExecStartPre=/usr/bin/test -f /tmp/anything")

    @unittest.skipIf(os.name == "nt", "Root-owned permit layout is exercised on Linux CI")
    def test_legacy_permit_candidates_are_limited_to_previous_sha(self):
        with tempfile.TemporaryDirectory() as temp_dir:
            permit_root = Path(temp_dir) / "runner-order-enable"
            runner_dir = permit_root / "PENGU_V8"
            runner_dir.mkdir(parents=True)
            old_sha = "8de75d21b838e495af70744f6381717ba5048292"
            (runner_dir / f"{old_sha}.order-enable.json").write_text("{}", encoding="utf-8")
            with mock.patch.object(gate, "PERMIT_ROOT", permit_root):
                candidates = gate._legacy_permit_candidates("PENGU_V8", gate.BUNDLE_SOURCE_SHA)
            self.assertEqual(candidates, [runner_dir / f"{old_sha}.order-enable.json"])

    def test_legacy_archive_destination_is_reversible_and_run_bound(self):
        source = Path.cwd() / "etc" / "disdex" / "runner-order-enable" / "PENGU_V8" / "8de75d21.order-enable.json"
        destination = gate._legacy_archive_destination(source, RUN_ID)
        self.assertEqual(destination.parent, source.parent)
        self.assertTrue(str(destination).endswith(f".retired-{RUN_ID}"))

    @unittest.skipIf(os.name == "nt", "Root-owned archive move is exercised on Linux CI")
    def test_legacy_archive_move_preserves_bytes_and_is_reversible(self):
        with tempfile.TemporaryDirectory() as temp_dir:
            source = Path(temp_dir) / "old.order-enable.json"
            source.write_bytes(b"immutable legacy permit bytes\n")
            destination = gate._legacy_archive_destination(source, RUN_ID)
            with mock.patch.object(gate, "root_immutable"):
                result = gate._archive_legacy_path(source, destination)
            self.assertFalse(source.exists())
            self.assertEqual(destination.read_bytes(), b"immutable legacy permit bytes\n")
            self.assertEqual(result["original"], str(source))
            self.assertEqual(result["archive"], str(destination))



    @unittest.skipIf(os.name == "nt", "Symlink-chain trust is exercised on Linux CI")
    def test_fet_tsx_runtime_accepts_immutable_shared_release_chain(self):
        with tempfile.TemporaryDirectory() as temp_dir:
            root = Path(temp_dir) / "releases"
            candidate_sha = gate.BUNDLE_SOURCE_SHA
            bridge_sha = "b" * 40
            runtime_sha = "d" * 40
            candidate = root / candidate_sha
            bridge = root / bridge_sha
            runtime = root / runtime_sha
            for release in (candidate, bridge, runtime):
                release.mkdir(parents=True)
                marker = release / ".disdex-release-sha"
                marker.write_text(release.name + "\n", encoding="utf-8")
                os.chmod(marker, 0o444)
            (runtime / "node_modules" / "tsx" / "dist").mkdir(parents=True)
            cli = runtime / "node_modules" / "tsx" / "dist" / "cli.mjs"
            cli.write_text("#!/usr/bin/env node\n", encoding="utf-8")
            os.chmod(cli, 0o444)
            (runtime / "node_modules" / ".bin").mkdir()
            os.symlink("../tsx/dist/cli.mjs", runtime / "node_modules" / ".bin" / "tsx")
            os.symlink(runtime / "node_modules", bridge / "node_modules")
            os.symlink(bridge / "node_modules", candidate / "node_modules")
            with mock.patch.object(gate, "RELEASE_ROOT", root), self._runtime_test_overrides():
                resolved = gate._validate_tsx_runtime_for_release(
                    release=candidate,
                    tsx=candidate / "node_modules" / ".bin" / "tsx",
                )
            self.assertEqual(resolved, cli.resolve())

    @unittest.skipIf(os.name == "nt", "Symlink-chain trust is exercised on Linux CI")
    def test_fet_tsx_runtime_rejects_release_escape(self):
        with tempfile.TemporaryDirectory() as temp_dir:
            base = Path(temp_dir)
            root = base / "releases"
            candidate = root / gate.BUNDLE_SOURCE_SHA
            candidate.mkdir(parents=True)
            marker = candidate / ".disdex-release-sha"
            marker.write_text(gate.BUNDLE_SOURCE_SHA + "\n", encoding="utf-8")
            os.chmod(marker, 0o444)
            outside = base / "outside"
            (outside / "node_modules" / "tsx" / "dist").mkdir(parents=True)
            cli = outside / "node_modules" / "tsx" / "dist" / "cli.mjs"
            cli.write_text("#!/usr/bin/env node\n", encoding="utf-8")
            os.chmod(cli, 0o444)
            (outside / "node_modules" / ".bin").mkdir()
            os.symlink("../tsx/dist/cli.mjs", outside / "node_modules" / ".bin" / "tsx")
            os.symlink(outside / "node_modules", candidate / "node_modules")
            with mock.patch.object(gate, "RELEASE_ROOT", root), self._runtime_test_overrides():
                with self.assertRaisesRegex(ValueError, "FET_STATE_MIGRATOR_RUNTIME"):
                    gate._validate_tsx_runtime_for_release(
                        release=candidate,
                        tsx=candidate / "node_modules" / ".bin" / "tsx",
                    )

    def test_readiness_release_requires_root_and_nonwritable_deploy_group_assets(self):
        for group, owner, permissions, metadata_allowed, accepted in (
            (1000, 0, 0o2555, True, True),
            (1000, 0, 0o2555, False, False),
            (1000, 1000, 0o2555, True, False),
            (1000, 0, 0o2575, True, False),
            (1000, 0, 0o2755, True, False),
            (1002, 0, 0o2555, True, False),
            (0, 0, 0o2555, False, True),
        ):
            with self.subTest(group=group, owner=owner, permissions=permissions, readiness=metadata_allowed):
                directory = mock.Mock()
                directory.lstat.return_value = mock.Mock(st_uid=owner, st_gid=group, st_mode=stat.S_IFDIR | permissions)
                directory.is_symlink.return_value = False
                if accepted:
                    gate.trusted_dir(directory, allow_readiness_deploy_group=metadata_allowed)
                else:
                    with self.assertRaisesRegex(ValueError, "ROOT_DIR_INVALID"):
                        gate.trusted_dir(directory, allow_readiness_deploy_group=metadata_allowed)

    @unittest.skipIf(os.name == "nt", "Symlink-chain trust is exercised on Linux CI")
    def test_fet_tsx_runtime_rejects_writable_target(self):
        with tempfile.TemporaryDirectory() as temp_dir:
            root = Path(temp_dir) / "releases"
            candidate = root / gate.BUNDLE_SOURCE_SHA
            candidate.mkdir(parents=True)
            marker = candidate / ".disdex-release-sha"
            marker.write_text(gate.BUNDLE_SOURCE_SHA + "\n", encoding="utf-8")
            os.chmod(marker, 0o444)
            (candidate / "node_modules" / "tsx" / "dist").mkdir(parents=True)
            cli = candidate / "node_modules" / "tsx" / "dist" / "cli.mjs"
            cli.write_text("#!/usr/bin/env node\n", encoding="utf-8")
            os.chmod(cli, 0o664)
            (candidate / "node_modules" / ".bin").mkdir()
            os.symlink("../tsx/dist/cli.mjs", candidate / "node_modules" / ".bin" / "tsx")
            with mock.patch.object(gate, "RELEASE_ROOT", root), self._runtime_test_overrides():
                with self.assertRaisesRegex(ValueError, "FET_STATE_MIGRATOR_RUNTIME_WRITABLE"):
                    gate._validate_tsx_runtime_for_release(
                        release=candidate,
                        tsx=candidate / "node_modules" / ".bin" / "tsx",
                    )


    def test_runner_heartbeat_validation_accepts_fresh_sha_bound_record(self):
        unit = "disdex-pengu-dual-ls-v2@faa64802b343fb8815f99293f9b4084c12cc9233.service"
        value = {
            "schema": "disdex-runner-heartbeat/v1",
            "runnerId": "PENGU_V8",
            "serviceUnit": unit,
            "runtimeSha": gate.BUNDLE_SOURCE_SHA,
            "expectedSha": gate.BUNDLE_SOURCE_SHA,
            "workingDirectory": f"/home/deploy/disdex-trading/releases/{gate.BUNDLE_SOURCE_SHA}",
            "mode": "MONITOR_ONLY",
            "newOrdersAllowed": False,
            "orderPermission": "DENIED_BLOCKED",
            "heartbeatAt": NOW - 1_000,
            "lastTickAt": NOW - 2_000,
            "mainPid": 1234,
            "nRestarts": 0,
        }
        result = gate.validate_runner_heartbeat(
            value, runner="PENGU_V8", source_sha=gate.BUNDLE_SOURCE_SHA,
            unit=unit, now_ms=NOW, require_monitor_only=True,
        )
        self.assertEqual(result["runner"], "PENGU_V8")
        self.assertEqual(result["heartbeatAt"], NOW - 1_000)

    def test_v52_monitor_heartbeat_contract_accepts_native_readonly_schema(self):
        unit = "disdex-v52-aster-only@faa64802b343fb8815f99293f9b4084c12cc9233.service"
        value = {
            "schema": "disdex-v52-monitor-heartbeat/v1",
            "runnerId": "V52_MONITOR",
            "serviceUnit": unit,
            "runtimeSha": gate.BUNDLE_SOURCE_SHA,
            "expectedSha": gate.BUNDLE_SOURCE_SHA,
            "workingDirectory": f"/home/deploy/disdex-trading/releases/{gate.BUNDLE_SOURCE_SHA}",
            "mode": "MONITOR_ONLY",
            "newOrdersAllowed": False,
            "orderPermission": None,
            "permissionEvaluation": "MONITOR_ONLY_NO_ORDER_PATH",
            "status": "observing",
            "heartbeatAt": NOW - 1_000,
            "lastTickAt": NOW - 2_000,
            "mainPid": 1234,
            "nRestarts": None,
            "ordersSent": 0,
            "cancelsSent": 0,
            "positionChangesSent": 0,
        }
        result = gate.validate_runner_heartbeat(
            value, runner="V52", source_sha=gate.BUNDLE_SOURCE_SHA,
            unit=unit, now_ms=NOW, require_monitor_only=True,
        )
        self.assertEqual(result["runner"], "V52")
        self.assertEqual(result["orderPermission"], None)


    def test_runner_heartbeat_validation_rejects_stale_record(self):
        unit = "disdex-pengu-dual-ls-v2@faa64802b343fb8815f99293f9b4084c12cc9233.service"
        value = {
            "schema": "disdex-runner-heartbeat/v1",
            "runnerId": "PENGU_V8",
            "serviceUnit": unit,
            "runtimeSha": gate.BUNDLE_SOURCE_SHA,
            "expectedSha": gate.BUNDLE_SOURCE_SHA,
            "workingDirectory": f"/home/deploy/disdex-trading/releases/{gate.BUNDLE_SOURCE_SHA}",
            "mode": "MONITOR_ONLY",
            "newOrdersAllowed": False,
            "orderPermission": "DENIED_BLOCKED",
            "heartbeatAt": NOW - gate.HEARTBEAT_MAX_AGE_MS - 1,
            "lastTickAt": NOW - gate.HEARTBEAT_MAX_AGE_MS - 2,
        }
        with self.assertRaisesRegex(ValueError, "RUNNER_HEARTBEAT_STALE"):
            gate.validate_runner_heartbeat(
                value, runner="PENGU_V8", source_sha=gate.BUNDLE_SOURCE_SHA,
                unit=unit, now_ms=NOW, require_monitor_only=True,
            )

    def test_runner_heartbeat_validation_rejects_stale_last_tick(self):
        unit = "disdex-idle-priority-short@faa64802b343fb8815f99293f9b4084c12cc9233.service"
        value = {
            "schema": "disdex-runner-heartbeat/v1",
            "runnerId": "IDLE_PRIORITY_SHORT",
            "serviceUnit": unit,
            "runtimeSha": gate.BUNDLE_SOURCE_SHA,
            "expectedSha": gate.BUNDLE_SOURCE_SHA,
            "workingDirectory": f"/home/deploy/disdex-trading/releases/{gate.BUNDLE_SOURCE_SHA}",
            "mode": "MONITOR_ONLY",
            "newOrdersAllowed": False,
            "orderPermission": "DENIED_BLOCKED",
            "heartbeatAt": NOW - 1_000,
            "lastTickAt": NOW - gate.HEARTBEAT_MAX_AGE_MS - 1,
        }
        with self.assertRaisesRegex(ValueError, "RUNNER_TICK_STALE"):
            gate.validate_runner_heartbeat(
                value, runner="IDLE_PRIORITY_SHORT", source_sha=gate.BUNDLE_SOURCE_SHA,
                unit=unit, now_ms=NOW, require_monitor_only=True,
            )


    def test_service_stability_accepts_three_unchanged_samples(self):
        snapshot = {
            "activeState": "active",
            "subState": "running",
            "pid": 1234,
            "nRestarts": 2,
            "workingDirectory": f"/home/deploy/disdex-trading/releases/{gate.BUNDLE_SOURCE_SHA}",
        }
        with mock.patch.object(gate, "_service_runtime_snapshot", return_value=snapshot), \
             mock.patch.object(gate, "validate_runner_heartbeat"), \
             mock.patch.object(gate, "_now_ms", return_value=NOW):
            result = gate.validate_service_runtime_stability(
                unit="disdex-pengu-dual-ls-v2@faa64802b343fb8815f99293f9b4084c12cc9233.service",
                runner="PENGU_V8", source_sha=gate.BUNDLE_SOURCE_SHA,
                expected_pid=1234, expected_nrestarts=2,
                sample_count=3, interval_seconds=0, sleep_fn=lambda _seconds: None,
            )
        self.assertEqual(result["samples"], 3)
        self.assertEqual(result["nRestarts"], 2)

    def test_service_stability_rejects_restart_count_change(self):
        first = {
            "activeState": "active", "subState": "running", "pid": 1234,
            "nRestarts": 2,
            "workingDirectory": f"/home/deploy/disdex-trading/releases/{gate.BUNDLE_SOURCE_SHA}",
        }
        changed = dict(first)
        changed["nRestarts"] = 3
        snapshots = iter((first, first, changed))
        with mock.patch.object(gate, "_service_runtime_snapshot", side_effect=lambda _unit: next(snapshots)), \
             mock.patch.object(gate, "validate_runner_heartbeat"), \
             mock.patch.object(gate, "_now_ms", return_value=NOW):
            with self.assertRaisesRegex(ValueError, "RUNNER_RESTART_COUNT_CHANGED"):
                gate.validate_service_runtime_stability(
                    unit="disdex-pengu-dual-ls-v2@faa64802b343fb8815f99293f9b4084c12cc9233.service",
                    runner="PENGU_V8", source_sha=gate.BUNDLE_SOURCE_SHA,
                    expected_pid=1234, expected_nrestarts=2,
                    sample_count=3, interval_seconds=0, sleep_fn=lambda _seconds: None,
                )


    def test_pengu_live_launch_exports_adopted_gross_over_stale_envfile(self):
        _env, command = gate._live_runtime_contract(
            runner="PENGU_V8", source_sha=gate.BUNDLE_SOURCE_SHA,
            unit="disdex-pengu-dual-ls-v2@faa64802b343fb8815f99293f9b4084c12cc9233.service",
        )
        self.assertIn("PENGU_DUAL_LS_V2_MAX_GROSS=1.0", command)
        self.assertIn("PENGU_GROSS_CAP=1.0", command)
        self.assertIn("PENGU_DUAL_LS_V2_PORTFOLIO_GROSS_CAP=3.0", command)

    def test_q102_live_contract_pins_disjoint_high_vol_universe(self):
        env, command = gate._live_runtime_contract(
            runner="QUALITY102_CAUSAL_V1",
            source_sha=gate.BUNDLE_SOURCE_SHA,
            unit="disdex-quality102-causal-v1@%s.service" % gate.BUNDLE_SOURCE_SHA,
        )
        self.assertIn(
            "Environment=QUALITY102_CAUSAL_V1_SYMBOLS=SUIUSDT,SEIUSDT,APTUSDT,ARBUSDT,OPUSDT,ENAUSDT,ONDOUSDT,FILUSDT,TRXUSDT",
            env,
        )
        self.assertIn("Environment=QUALITY102_CAUSAL_V1_SELECTOR_MODE=CAUSAL_V4", env)
        self.assertIn("disdex-quality102-causal-v1-live-runner.ts", command)


    def test_goal_claim_accepts_approved_envelope_and_rejects_other_run(self):
        row = bundle_approval()
        goal = {
            "schema": "disdex-owner-purpose-campaign/v1", "kind": "RESTORE_RUNNER_LIVE",
            "operation": gate.BUNDLE_OPERATION, "scope": gate.BUNDLE_SCOPE,
            "subject": gate.BUNDLE_SCOPE, "ordersEnabled": True,
            "target": gate.DEPLOYMENT_TARGET, "safeguardProfile": "FAIL_CLOSED_SIGNED_ROOT_V1",
        }
        goal["fingerprint"] = gate.sha256(gate.canonical(goal))
        row.update(goal=goal, status="DISPATCHED", goalActiveClaim={
            "candidateSha": "a" * 40, "planSha256": "b" * 64,
            "runId": RUN_ID, "ciRunId": "12345", "ordersEnabled": True, "claimedAt": NOW-1000,
        })
        self.assertEqual(gate.validate_bundle_approval_record(
            row, approval_id=APPROVAL_ID, run_id=RUN_ID, now_ms=NOW), row)
        for key, value in [("runId", "999"), ("ordersEnabled", False), ("candidateSha", "invalid")]:
            with self.subTest(key=key):
                broken = dict(row, goalActiveClaim=dict(row["goalActiveClaim"], **{key:value}))
                with self.assertRaises(ValueError):
                    gate.validate_bundle_approval_record(broken, approval_id=APPROVAL_ID,
                                                        run_id=RUN_ID, now_ms=NOW)
        row["goal"] = dict(goal, subject="HYPE_TREND_LONG")
        with self.assertRaisesRegex(ValueError, "BUNDLE_GOAL_IDENTITY_MISMATCH"):
            gate.validate_bundle_approval_record(row, approval_id=APPROVAL_ID, run_id=RUN_ID, now_ms=NOW)

    @unittest.skipIf(os.name == "nt", "POSIX launch shell")
    def test_q102_launch_shell_overrides_inherited_symbols(self):
        import shlex
        import subprocess
        _, command = gate._live_runtime_contract(
            runner="QUALITY102_CAUSAL_V1", source_sha=gate.BUNDLE_SOURCE_SHA,
            unit="disdex-quality102-causal-v1@%s.service" % gate.BUNDLE_SOURCE_SHA)
        script = shlex.split(command)[2].split("; exec ", 1)[0]
        result = subprocess.run(
            ["/bin/sh", "-ec", script + '; printf "%s\\n" "$QUALITY102_CAUSAL_V1_SYMBOLS" "$QUALITY102_CAUSAL_V1_SELECTOR_MODE"'],
            env=dict(os.environ, QUALITY102_CAUSAL_V1_SYMBOLS="TAOUSDT",
                     QUALITY102_CAUSAL_V1_SELECTOR_MODE="LEGACY"),
            capture_output=True, text=True, check=True)
        self.assertEqual(result.stdout.splitlines(), [
            "SUIUSDT,SEIUSDT,APTUSDT,ARBUSDT,OPUSDT,ENAUSDT,ONDOUSDT,FILUSDT,TRXUSDT", "CAUSAL_V4"])


    def test_goal_token_verifies_control_plane_sha_and_runtime_manifest(self):
        goal_row = {"id": APPROVAL_ID, "goal": {"scope": gate.BUNDLE_SCOPE},
                    "goalActiveClaim": {"candidateSha": "a" * 40}}
        with mock.patch.object(gate, "root_immutable"), \
             mock.patch.object(gate, "_read_bundle_approval_store", return_value=goal_row), \
             mock.patch("scripts.ops.deploy.disdex_owner_approval.verify", return_value={"nonce": "test"}) as verify:
            import sys
            from scripts.ops.deploy import disdex_owner_approval
            with mock.patch.dict(sys.modules, {"disdex_owner_approval": disdex_owner_approval}):
                gate._bundle_authorize(approval_id=APPROVAL_ID, run_id=RUN_ID, token="signed")
            self.assertEqual(verify.call_args.args[3], "a" * 40)
            self.assertEqual(verify.call_args.args[6], gate.BUNDLE_PLAN_SHA256)


    @unittest.skipIf(os.name == "nt", "POSIX launch shell")
    def test_all_live_contract_settings_override_stale_environment_files(self):
        import shlex
        import subprocess
        for entry in gate.BUNDLE_ENTRIES:
            with self.subTest(runner=entry["runner"]):
                env_lines, command = gate._live_runtime_contract(
                    runner=entry["runner"], source_sha=gate.BUNDLE_SOURCE_SHA,
                    unit=entry["unitTemplate"].format(sha=gate.BUNDLE_SOURCE_SHA))
                expected = dict(line[len("Environment="):].split("=", 1) for line in env_lines)
                inherited = dict(os.environ)
                inherited.update({key: "STALE" for key in expected})
                script = shlex.split(command)[2].split("; exec ", 1)[0]
                result = subprocess.run(["/bin/sh", "-ec", script + "; /usr/bin/env"],
                                        env=inherited, capture_output=True, text=True, check=True)
                actual = dict(line.split("=", 1) for line in result.stdout.splitlines() if "=" in line)
                self.assertEqual({key: actual.get(key) for key in expected}, expected)


    def test_v4_live_contract_keeps_monitor_budget_proxy_binding(self):
        env, command = gate._live_runtime_contract(
            runner="V12_V4", source_sha=gate.BUNDLE_SOURCE_SHA,
            unit=f"disdex-v12-v4@{gate.BUNDLE_SOURCE_SHA}.service")
        required = (
            "DISDEX_ASTER_GLOBAL_RATE_BUDGET_PATH=/var/lib/disdex/shared/aster-rate-budget.json",
            f"DISDEX_ASTER_RATE_BUDGET_PROXY_SOCKET=/run/disdex-v4-budget-{gate.BUNDLE_SOURCE_SHA}/budget.sock",
        )
        for binding in required:
            self.assertIn("Environment=" + binding, env)
            self.assertIn(binding, command)


    def test_v96_source_accepts_root_owned_readonly_deploy_group_only(self):
        for uid, mode, accepted in ((0, stat.S_IFREG | 0o444, True),
                                    (1000, stat.S_IFREG | 0o444, False),
                                    (0, stat.S_IFREG | 0o644, False)):
            with self.subTest(uid=uid, mode=mode):
                source = mock.Mock()
                source.lstat.return_value = SimpleNamespace(st_mode=mode, st_uid=uid,
                                                              st_gid=1000, st_size=100)
                source.is_symlink.return_value = False
                source.read_bytes.return_value = b"immutable v96 source"
                release = mock.MagicMock()
                release.__truediv__.return_value = source
                locations = {"release": release, "permit_module": Path("/permit.ts"),
                             "v96_overlay": Path("/overlay/v96.ts")}
                installed = []
                with mock.patch.object(gate, "build_v96_kill_switch_overlay", return_value=b"overlay") as build, \
                     mock.patch.object(gate, "install_exact") as install:
                    if accepted:
                        self.assertEqual(gate._install_v96_permit_overlay(
                            {"runner": "PENGU_V8", "locations": locations}, installed), b"overlay")
                        install.assert_called_once_with(locations["v96_overlay"], b"overlay")
                        self.assertEqual(installed, [locations["v96_overlay"]])
                    else:
                        with self.assertRaisesRegex(ValueError, "V96_SOURCE_NOT_IMMUTABLE"):
                            gate._install_v96_permit_overlay(
                                {"runner": "PENGU_V8", "locations": locations}, installed)
                        build.assert_not_called()
                        install.assert_not_called()

    def test_v96_overlay_is_only_mounted_for_legacy_private_readers(self):
        for entry in gate.BUNDLE_ENTRIES:
            with self.subTest(runner=entry["runner"]):
                text = gate.build_dropin(
                    unit=entry["unitTemplate"].format(sha=gate.BUNDLE_SOURCE_SHA),
                    runner=entry["runner"], source_sha=gate.BUNDLE_SOURCE_SHA,
                    overlay_source=Path("/overlay/common.ts"), base_target=Path("/base"),
                    env_file=Path("/permit.env")).decode()
                self.assertEqual("disdex-v96-live-risk-controls.ts:" in text,
                                 entry["runner"] in gate.V96_PERMIT_RUNNERS)

    def test_v96_overlay_executes_permit_check_and_preserves_legacy_blocks(self):
        import subprocess
        root = Path(__file__).resolve().parents[2]
        source = (root / gate.V96_RISK_MODULE).read_bytes()
        with tempfile.TemporaryDirectory(dir=root / ".tmp" if (root / ".tmp").exists() else root) as temp:
            temp = Path(temp)
            stub = temp / "permit.ts"
            stub.write_text('export async function hasValidRunnerOrderPermit(x: any) {'
                            'return process.env.TEST_VALID_PERMIT === "true" && '
                            'x.runner === process.env.TEST_EXPECTED_RUNNER && '
                            'x.scope === process.env.TEST_EXPECTED_RUNNER && '
                            'x.approvalId === "approved" && x.planSha256 === "plan"; }')
            for runner in gate.V96_PERMIT_RUNNERS:
                overlay = temp / "overlay.ts"
                overlay.write_bytes(gate.build_v96_kill_switch_overlay(
                    source, runner=runner, permit_module_path=stub.as_posix()))
                hold_path = temp / "hold.json"
                case = temp / "case.ts"
                case.write_text(
                    'import {readDisDexV96KillSwitch as read} from "./overlay";'
                    'import {writeFileSync} from "node:fs";'
                    'import assert from "node:assert/strict";'
                    'async function main(){'
                    'const p=process.argv[2];'
                    'const h={active:true,action:"HOLD_PROTECTED",scope:"GLOBAL",'
                    'strategyId:"STABLE4_H48_CUTOVER",operator:"disdex-stable4-formal-owner-hold",'
                    'reason:"STABLE4_RESEARCH_ROLLOUT:"+"a".repeat(40),recoverable:false,activatedAt:"now"};'
                    'writeFileSync(p,JSON.stringify(h));'
                    'process.env.TEST_VALID_PERMIT="true";'
                    'assert.equal(await read(p),undefined);'
                    'process.env.TEST_EXPECTED_RUNNER="OTHER";'
                    'assert.equal((await read(p,{acceptStable4GlobalHold:true}))?.active,true);'
                    'await assert.rejects(()=>read(p),/active but invalid/);'
                    'process.env.TEST_VALID_PERMIT="false";'
                    'assert.equal((await read(p,{acceptStable4GlobalHold:true}))?.active,true);'
                    'process.env.TEST_VALID_PERMIT="true";'
                    'writeFileSync(p,JSON.stringify({...h,action:"FLATTEN_MANAGED"}));'
                    'await assert.rejects(()=>read(p),/active but invalid/);'
                    'writeFileSync(p,JSON.stringify({active:false}));'
                    'assert.equal(await read(p),undefined);'
                    '} main().catch(e=>{console.error(e);process.exit(1)});')
                inherited = dict(os.environ, TEST_EXPECTED_RUNNER=runner,
                                 DISDEX_RUNNER_ORDER_APPROVAL_ID="approved",
                                 DISDEX_RUNNER_ORDER_PLAN_SHA256="plan")
                subprocess.run(["node", str(root/"node_modules/tsx/dist/cli.mjs"),
                                str(case), str(hold_path)], cwd=root, env=inherited,
                               capture_output=True, text=True, check=True)


    def test_dropin_grants_only_live_tick_and_named_pengu_state_directories(self):
        for entry in gate.BUNDLE_ENTRIES:
            with self.subTest(runner=entry["runner"]):
                text = gate.build_dropin(
                    unit=entry["unitTemplate"].format(sha=gate.BUNDLE_SOURCE_SHA),
                    runner=entry["runner"], source_sha=gate.BUNDLE_SOURCE_SHA,
                    overlay_source=Path("/overlay"), base_target=Path("/base"),
                    env_file=Path("/permit.env")).decode()
                paths = [line for line in text.splitlines() if line.startswith("ReadWritePaths=")]
                expected = ["ReadWritePaths=/var/lib/disdex/runner-health/ticks"]
                if entry["runner"] == "PENGU_V8":
                    expected.insert(0, "ReadWritePaths=/var/lib/disdex/pengu-dual-ls-v2")
                self.assertEqual(paths, expected)
                self.assertNotIn("ProtectSystem=false", text)
                self.assertNotIn("ReadWritePaths=/var/lib/disdex\\n", text)


    def test_v4_execution_migration_preserves_history_and_requires_signed_proof(self):
        source = gate.BUNDLE_SOURCE_SHA
        before = {"schema": 2, "releaseSha": "a"*40, "revision": 17,
                  "state": {"journal": [{"type": "HISTORICAL"}]}, "intents": {"cid": {"stage": "TERMINAL"}},
                  "protections": {"leg": {"phase": "CLOSED"}}}
        after = dict(before, releaseSha=source, legacyReleaseShas=["a"*40])
        state_path = mock.Mock()
        state_path.exists.return_value = True
        state_path.lstat.return_value = SimpleNamespace(st_mode=stat.S_IFREG | 0o600,
                                                        st_uid=1000, st_size=1000)
        state_path.is_symlink.return_value = False
        proof = {"status": "V4_ACTIVE_LINEAGE_REBIND_APPLY_PASS", "oldSha": "a"*40,
                 "newSha": source, "backupPath": "/backup", "ordersSent": 0,
                 "cancelsSent": 0, "positionChangesSent": 0}
        with tempfile.TemporaryDirectory() as temp:
            release = Path(temp)/source
            (release/"scripts").mkdir(parents=True)
            (release/"scripts/v12-v4-active-lineage-rebind.ts").write_text("// fixture")
            with mock.patch.object(gate, "Path", return_value=state_path), \
                 mock.patch.object(gate, "RELEASE_ROOT", Path(temp)), \
                 mock.patch.object(gate, "_validate_tsx_runtime_for_release", return_value=Path("/tsx")), \
                 mock.patch.object(gate, "wait_for_aster_rate_budget_quiet"), \
                 mock.patch.object(gate.subprocess, "run", return_value=SimpleNamespace(
                     returncode=0, stdout=json.dumps(proof), stderr="")) as run:
                state_path.read_bytes.side_effect = [json.dumps(before).encode(), json.dumps(after).encode()]
                result = gate._migrate_v4_execution_lineage_if_needed(
                    source_sha=source, venue={"positions":0,"orders":0})
                self.assertEqual(result["status"], "V4_EXECUTION_LINEAGE_MIGRATED")
                self.assertIn("--old-sha", run.call_args.args[0][2])
                self.assertIn("I_ACK_V12_V4_ACTIVE_LINEAGE_REBIND_AFTER_SIGNED_RECONCILIATION",
                              run.call_args.args[0][2])
                with self.assertRaisesRegex(ValueError, "V4_LINEAGE_REQUIRES_FLAT_VENUE"):
                    gate._migrate_v4_execution_lineage_if_needed(
                        source_sha=source, venue={"positions":1,"orders":0})
                run.return_value.returncode = 2
                run.return_value.stderr = "V4_ACTIVE_REBIND_PENDING_EXPOSURE"
                state_path.read_bytes.side_effect = [json.dumps(before).encode()]
                with self.assertRaisesRegex(ValueError, "V4_EXECUTION_LINEAGE_MIGRATION_FAILED"):
                    gate._migrate_v4_execution_lineage_if_needed(
                        source_sha=source, venue={"positions":0,"orders":0})


if __name__ == "__main__":
    unittest.main()
