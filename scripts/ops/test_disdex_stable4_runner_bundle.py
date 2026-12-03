"""Non-production contracts for the six-Runner Owner approval bundle."""
import hashlib
import json
import stat
import tempfile
import unittest
from pathlib import Path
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
    def test_manifest_file_hash_matches_root_bundle_plan(self):\r\n        manifest_path = Path(__file__).resolve().parents[2] / "config" / "stable4-dd30-runner-bundle-manifest.json"\r\n        manifest = json.loads(manifest_path.read_text(encoding="utf-8"))\r\n        actual = hashlib.sha256(json.dumps(\r\n            manifest, sort_keys=True, separators=(",", ":"), ensure_ascii=True, allow_nan=False,\r\n        ).encode("ascii")).hexdigest()\r\n        self.assertEqual(actual, gate.BUNDLE_PLAN_SHA256)\r\n        self.assertEqual(manifest["contractRevision"], gate.BUNDLE_CONTRACT_REVISION)\r\n\r\n    def test_bundle_scope_is_allowed_by_owner_signature_contract(self):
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
        self.assertEqual(gate.BUNDLE_SOURCE_SHA, "8de75d21b838e495af70744f6381717ba5048292")
        self.assertEqual(gate.BUNDLE_PLAN_SHA256,
                         "49c8b6cd5a170c8f9ba30c573e8e5c60b6022ea2f538fbab5de0b4a1fb938a3e")
        self.assertEqual(gate.BUNDLE_CONTRACT_REVISION,
                         "d1d7fd0744114e9790ef19019e371bd24c68a60759289b3d61531ecc39ee9a07")
        self.assertTrue(all(entry["sourceSha"] == gate.BUNDLE_SOURCE_SHA for entry in gate.BUNDLE_ENTRIES))
        self.assertTrue(all(entry["planSha256"] ==
                        "05e18507454140dee2bb12dee20b4a96843e892ad093818bc4e5aceee4137a93"
                            for entry in gate.BUNDLE_ENTRIES))

    def test_stale_flat_idle_residual_refresh_is_atomic_and_read_only(self):
        state = {
            "schema": "disdex-idle-residual-long-state/v1",
            "runtimeSha": gate.BUNDLE_SOURCE_SHA,
            "updatedAt": NOW - gate.IDLE_RESIDUAL_STATE_MAX_AGE_MS - 1,
            "position": None,
            "pending": None,
            "manualReview": None,
            "lastDecision": None,
            "failures": [],
        }
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "residual-long-state.json"
            before_bytes = (json.dumps(state, indent=2) + "\n").encode()
            path.write_bytes(before_bytes)
            with mock.patch.object(gate, "_now_ms", return_value=NOW):
                result = gate._refresh_idle_residual_flat_state(path, gate.BUNDLE_SOURCE_SHA, RUN_ID)
            self.assertEqual(result["status"], "IDLE_RESIDUAL_FLAT_STALE_REFRESH_PASS")
            after = json.loads(path.read_text(encoding="utf-8"))
            self.assertEqual({**state, "updatedAt": NOW}, after)
            self.assertEqual(Path(result["backupPath"]).read_bytes(), before_bytes)
            self.assertEqual(stat.S_IMODE(path.stat().st_mode), stat.S_IMODE(Path(result["backupPath"]).stat().st_mode))
            self.assertEqual((result["ordersSent"], result["cancelsSent"], result["positionChangesSent"]), (0, 0, 0))

    def test_stale_nonflat_idle_residual_refuses_refresh_without_state_mutation(self):
        state = {
            "schema": "disdex-idle-residual-long-state/v1",
            "runtimeSha": gate.BUNDLE_SOURCE_SHA,
            "updatedAt": NOW - gate.IDLE_RESIDUAL_STATE_MAX_AGE_MS - 1,
            "position": {"symbol": "DOGEUSDT"},
            "pending": None,
            "manualReview": None,
            "failures": [],
        }
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "residual-long-state.json"
            before_bytes = (json.dumps(state, indent=2) + "\n").encode()
            path.write_bytes(before_bytes)
            with mock.patch.object(gate, "_now_ms", return_value=NOW):
                with self.assertRaisesRegex(ValueError, "IDLE_RESIDUAL_FLAT_REFRESH_EXPOSURE_PRESENT"):
                    gate._refresh_idle_residual_flat_state(path, gate.BUNDLE_SOURCE_SHA, RUN_ID)
            self.assertEqual(path.read_bytes(), before_bytes)
            self.assertEqual(list(Path(directory).glob("*before-flat-stale-recovery*")), [])

    def test_fresh_idle_residual_is_a_noop(self):
        state = {
            "schema": "disdex-idle-residual-long-state/v1",
            "runtimeSha": gate.BUNDLE_SOURCE_SHA,
            "updatedAt": NOW - 1_000,
            "position": None,
            "pending": None,
            "manualReview": None,
            "failures": [],
        }
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "residual-long-state.json"
            before_bytes = (json.dumps(state, indent=2) + "\n").encode()
            path.write_bytes(before_bytes)
            with mock.patch.object(gate, "_now_ms", return_value=NOW):
                result = gate._refresh_idle_residual_flat_state(path, gate.BUNDLE_SOURCE_SHA, RUN_ID)
            self.assertEqual(result["status"], "IDLE_RESIDUAL_STATE_FRESH")
            self.assertEqual(path.read_bytes(), before_bytes)
            self.assertEqual(list(Path(directory).glob("*before-flat-stale-recovery*")), [])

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

    def test_live_wiring_allows_explicit_false_v52_monitor_flag(self):
        unit = f"disdex-v52-aster-only@{gate.BUNDLE_SOURCE_SHA}.service"
        live_command = (
            "/usr/bin/env DISDEX_V52_MONITOR_ONLY=false "
            f"/home/deploy/disdex-trading/releases/{gate.BUNDLE_SOURCE_SHA}/.venv2/bin/python "
            f"/home/deploy/disdex-trading/releases/{gate.BUNDLE_SOURCE_SHA}/scripts/"
            "disdex_v52_aster_only_live_engine.py --mode live --daemon"
        )
        def systemd_exec_start(argv):
            return (
                "{ path=/usr/bin/env ; argv[]=" + argv
                + " ; ignore_errors=no ; start_time=[Wed 2026-12-02 21:40:00 JST]"
                " ; stop_time=[n/a] ; pid=2712007 ; code=(null) ; status=0/0 }"
            )

        with mock.patch.object(gate, "_validate_common_wiring"), mock.patch.object(
            gate, "_service_property", return_value=systemd_exec_start(live_command)
        ):
            gate._validate_live_wiring(unit, "V52")

        for command in (
            live_command.replace("DISDEX_V52_MONITOR_ONLY=false", "DISDEX_V52_MONITOR_ONLY=true"),
            live_command + " --monitor-only-daemon",
            live_command.replace(
                "DISDEX_V52_MONITOR_ONLY=false",
                "DISDEX_V52_MONITOR_ONLY=false DISDEX_V52_ASTER_ONLY_LIVE_EXECUTION_ENABLED=false",
            ),
        ):
            with self.subTest(command=command), mock.patch.object(
                gate, "_validate_common_wiring"
            ), mock.patch.object(gate, "_service_property", return_value=systemd_exec_start(command)):
                with self.assertRaisesRegex(ValueError, "RUNNER_LIVE_COMMAND_REMAINS_MONITOR_ONLY:V52"):
                    gate._validate_live_wiring(unit, "V52")

        for malformed in (live_command, systemd_exec_start(live_command) * 2):
            with self.subTest(value=malformed), mock.patch.object(
                gate, "_validate_common_wiring"
            ), mock.patch.object(gate, "_service_property", return_value=malformed):
                with self.assertRaisesRegex(ValueError, "RUNNER_LIVE_COMMAND_PARSE_FAILED:V52"):
                    gate._validate_live_wiring(unit, "V52")

    def test_live_dropins_replace_monitor_entrypoints_and_add_root_gate(self):
        for runner in gate.BUNDLE_ACTIVATION_GROUP:
            raw = gate.build_live_dropin(
                unit=f"disdex-{runner.lower()}@{gate.BUNDLE_SOURCE_SHA}.service",
                runner=runner,
                source_sha=gate.BUNDLE_SOURCE_SHA,
                overlay_source=gate.Path("/var/lib/disdex/runner-order-enable") / runner / "kill-switch.ts",
                base_target=gate.Path("/home/deploy/disdex-trading/releases") / gate.BUNDLE_SOURCE_SHA / "lib/disdex-shared-kill-switch.ts",
                env_file=gate.Path("/etc/disdex/runner-order-enable") / runner / "permit.env",
            ).decode()
            self.assertIn("ExecStart=\n", raw)
            self.assertIn("disdex-live-operator-activation-gate.mjs", raw)
            self.assertIn("Environment=DISDEX_OPERATOR_ACTIVATION_PATH=", raw)
            self.assertNotIn("--monitor-only", raw)
            self.assertNotIn("MODE=SHADOW", raw)

    def test_live_dropins_keep_pinned_runtime_and_safety_contracts(self):
        for runner in gate.BUNDLE_ACTIVATION_GROUP:
            raw = gate.build_live_dropin(
                unit=f"disdex-{runner.lower()}@{gate.BUNDLE_SOURCE_SHA}.service",
                runner=runner,
                source_sha=gate.BUNDLE_SOURCE_SHA,
                overlay_source=gate.Path("/var/lib/disdex/runner-order-enable") / runner / "kill-switch.ts",
                base_target=gate.Path("/home/deploy/disdex-trading/releases") / gate.BUNDLE_SOURCE_SHA / "lib/disdex-shared-kill-switch.ts",
                env_file=gate.Path("/etc/disdex/runner-order-enable") / runner / "permit.env",
            ).decode()
            self.assertIn("Environment=STRICT_PORTFOLIO_PLANNER_ACTIVE=true", raw)
            normalized = raw.replace("\\", "/")
            self.assertIn("Environment=DISDEX_SHARED_KILL_SWITCH_FILE=/var/lib/disdex/shared/kill-switch.json", normalized)
            self.assertIn("Environment=DISDEX_PENDING_EXPOSURE_REGISTRY_PATH=/var/lib/disdex/shared/pending-exposure.json", normalized)
            # EnvironmentFile entries from the legacy unit can contain an old
            # runtime SHA. The actual LIVE process must receive the immutable
            # candidate identity at ExecStart, independent of systemd's
            # EnvironmentFile precedence.
            self.assertIn(
                f"ExecStart=/usr/bin/env DISDEX_RELEASE_SHA={gate.BUNDLE_SOURCE_SHA}",
                normalized,
            )
            self.assertIn(
                f"DISDEX_RUNTIME_COMMIT_SHA={gate.BUNDLE_SOURCE_SHA}",
                normalized,
            )
        v52 = gate.build_live_dropin(
            unit=f"disdex-v52-aster-only@{gate.BUNDLE_SOURCE_SHA}.service",
            runner="V52",
            source_sha=gate.BUNDLE_SOURCE_SHA,
            overlay_source=gate.Path("/tmp/overlay"),
            base_target=gate.Path("/tmp/base"),
            env_file=gate.Path("/tmp/permit.env"),
        ).decode()
        self.assertIn(f"{gate.BUNDLE_SOURCE_SHA}/.venv2/bin/python", v52.replace("\\", "/"))
        self.assertIn("Environment=DISDEX_V52_ASTER_ONLY_LIVE_EXECUTION_ENABLED=true", v52)

    def test_live_dropin_allows_runner_persistent_state_under_strict_protection(self):
        raw = gate.build_live_dropin(
            unit=f"disdex-pengu-dual-ls-v2@{gate.BUNDLE_SOURCE_SHA}.service",
            runner="PENGU_V8",
            source_sha=gate.BUNDLE_SOURCE_SHA,
            overlay_source=gate.Path("/tmp/overlay"),
            base_target=gate.Path("/tmp/base"),
            env_file=gate.Path("/tmp/permit.env"),
        ).decode().replace("\\", "/")
        self.assertIn(
            "ReadWritePaths=/var/lib/disdex/pengu-dual-ls-v2 /var/lib/disdex/shared",
            raw,
        )

    def test_v4_lineage_reader_accepts_current_bounded_orders_ledger(self):
        path = gate.Path("/var/lib/disdex/v12-v4/orders.json")
        fake_stat = mock.Mock(st_mode=stat.S_IFREG | 0o600, st_size=2_839_784)
        with mock.patch.object(gate.Path, "lstat", return_value=fake_stat), \
             mock.patch.object(gate.Path, "is_symlink", return_value=False), \
             mock.patch.object(gate.Path, "read_text", return_value=json.dumps({"releaseSha": gate.BUNDLE_SOURCE_SHA})):
            value, raw = gate._read_runtime_state(path, ("releaseSha",))
        self.assertEqual(value, gate.BUNDLE_SOURCE_SHA)
        self.assertIn("releaseSha", raw)

    def test_non_v4_lineage_reader_keeps_generic_two_megabyte_guard(self):
        path = gate.Path("/var/lib/disdex/fet-brk48-residual/state.json")
        fake_stat = mock.Mock(st_mode=stat.S_IFREG | 0o600, st_size=2_000_001)
        with mock.patch.object(gate.Path, "lstat", return_value=fake_stat), \
             mock.patch.object(gate.Path, "is_symlink", return_value=False):
            with self.assertRaisesRegex(ValueError, "STATE_LINEAGE_FILE_TOO_LARGE"):
                gate._read_runtime_state(path, ("runtimeSha",))

    def test_activation_artifacts_are_split_and_exclude_hype(self):
        artifacts = gate.build_bundle_activation_artifacts(bundle_approval(), NOW - 10_000)
        self.assertEqual(set(artifacts), {"global", "v4", "q102", "v52"})
        self.assertNotIn("HYPE_TREND_LONG", artifacts["global"]["approvedRunners"])
        self.assertIn("PENGU_V8", artifacts["global"]["approvedRunners"])
        self.assertEqual(artifacts["v4"]["target"], "V12_V4_V2_M150_D05_CORE_NATIVE")
        for value in artifacts.values():
            self.assertTrue(value["ordersEnabled"])
            self.assertEqual(value["approvedSha"], gate.BUNDLE_SOURCE_SHA)

if __name__ == "__main__":
    unittest.main()


