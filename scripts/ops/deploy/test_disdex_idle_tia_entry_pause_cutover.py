import hashlib
import json
from pathlib import Path, PurePosixPath
import unittest
from unittest.mock import patch

import disdex_q102_guard_cutover as cutover
import disdex_runner_scoped_order_enable as gate


class IdleTiaEntryPauseCutoverTests(unittest.TestCase):
    def test_idle_hold_launch_contract_requires_only_the_canonical_path(self):
        sha = gate.IDLE_HOLD_RECOVERY_SOURCE_SHA
        root = Path("/immutable-overlays/idle")
        hold = PurePosixPath("/var/lib/disdex/shared/kill-switch.json")
        with patch.object(gate, "RELEASE_ROOT", PurePosixPath("/home/deploy/disdex-trading/releases")), \
                patch.object(gate, "HOLD_PATH", hold):
            idle = gate.build_dropin(unit=f"disdex-idle-priority-short@{sha}.service", runner=cutover.IDLE_SCOPE,
                                     source_sha=sha, overlay_source=root / "overlay.ts", base_target=root / "target.ts",
                                     env_file=root / "permit.env").decode()
        assignment = f"DISDEX_SHARED_KILL_SWITCH_FILE={hold}"
        self.assertIn("Environment=" + assignment, idle)
        self.assertIn(assignment, next(line for line in idle.splitlines() if line.startswith("ExecStart=/bin/sh")))
        self.assertIn("UnsetEnvironment=" + " ".join(gate.IDLE_HOLD_ALIASES), idle)
        with patch.object(gate, "HOLD_PATH", hold):
            canonical = assignment.encode()
            cutover.verify_idle_hold_environment([canonical])
            for entries in ([], [canonical, canonical], [canonical, b"PENGU_DUAL_LS_V2_KILL_SWITCH_FILE=/legacy"],
                            [b"DISDEX_SHARED_KILL_SWITCH_FILE=/legacy"]):
                with self.subTest(entries=entries), self.assertRaisesRegex(ValueError, "IDLE_HOLD_ENVIRONMENT_MISMATCH"):
                    cutover.verify_idle_hold_environment(entries)

    def test_plan_binds_pause_role_and_predecessor(self):
        path = Path(__file__).resolve().parents[3] / "docs/implementation/idle-tia-entry-pause/plan.json"
        plan = json.loads(path.read_bytes())
        cutover.validate_plan(plan)
        child_raw = path.with_name("render-monitor-recovery-contract.json").read_bytes().replace(b"\r\n", b"\n")
        child = json.loads(child_raw)
        self.assertEqual(hashlib.sha256(child_raw).hexdigest(), plan["childPlanSha256"])
        self.assertEqual(child["sourceSha"], plan["sourceSha"])
        self.assertTrue(child["renderMonitorOnly"])
        for key, replacement in (
            ("scope", "V52"), ("entryPausedSymbol", "TAOUSDT"),
            ("previousSourceSha", "1" * 40), ("v4SourceSha", "2" * 40),
            ("idleTransition", "CLEAR_MANUAL_REVIEW"),
        ):
            with self.subTest(key=key), self.assertRaises(ValueError):
                cutover.validate_plan({**plan, key: replacement})

    def test_root_issuer_digest_matches_the_executor_manifest(self):
        directory = Path(__file__).resolve().parent
        plan_path = directory.parents[2] / "docs/implementation/idle-tia-entry-pause/plan.json"
        plan = json.loads(plan_path.read_bytes())
        issuer = gate.BUNDLE_IDLE_CONTROL_ISSUER
        actual = hashlib.sha256((directory / issuer).read_bytes().replace(b"\r\n", b"\n")).hexdigest()
        self.assertEqual(actual, gate.BUNDLE_IDLE_CONTROL_ISSUER_SHA256)
        self.assertEqual(actual, plan["executorsSha256"][issuer])

    def test_warmup_requires_new_non_tia_decisions_in_each_tick(self):
        source = gate.IDLE_TIA_PAUSE_SOURCE_SHA
        meta = {"uid": 1000, "gid": 1000, "mode": 0o600}
        data = {
            "schema": "disdex-idle-priority-decision-details/v1",
            "runtimeSha": source, "updatedAt": 1500,
            "symbols": [{"symbol": symbol} for symbol in sorted(cutover.IDLE_TIA_PAUSE_ENTRY_SYMBOLS)],
        }
        for record, expected in (
            (data, True), ({**data, "updatedAt": 1000}, False),
            ({**data, "updatedAt": 2100}, False),
            ({**data, "runtimeSha": gate.IDLE_VOLUME_SOURCE_SHA}, False),
            ({**data, "symbols": data["symbols"] + [{"symbol": "TIAUSDT"}]}, False),
            ({**data, "symbols": data["symbols"][1:]}, False),
        ):
            with self.subTest(record=record), patch.object(
                cutover, "read_known_file", return_value=(meta, json.dumps(record).encode()),
            ):
                self.assertIs(cutover.idle_tia_pause_decision_ready(source, 2000, 1000), expected)



    def test_observation_recovery_preserves_healthy_flat_state(self):
        plan_path = Path(__file__).resolve().parents[3] / "docs/implementation/idle-tia-entry-pause/plan.json"
        plan = json.loads(plan_path.read_bytes())
        local = {"schema": "disdex-idle-priority-state/v2", "runtimeSha": plan["previousSourceSha"],
                 "positions": [], "pending": None, "manualReview": None,
                 "lastAcceptedBySymbol": {"RENDERUSDT": 30}, "failures": [], "updatedAt": 50,
                 "lastDecision": {"decisionTs": 10}}
        lineage = {k: v for k, v in local.items() if k not in ("updatedAt", "lastDecision")}
        plan["idleFlatLineageSha256"] = gate.sha256(gate.canonical(lineage))
        meta = {"uid": 1000, "gid": 1000, "mode": 0o600}
        for state in (local, {**local, "updatedAt": 75, "lastDecision": {"decisionTs": 70}}):
            with patch.object(cutover, "read_known_file", return_value=(meta, json.dumps(state).encode())):
                _, raw, recovered = cutover.idle_volume_review_recovery(plan)
            self.assertEqual(recovered, raw)
        for bad in ({"manualReview": "OTHER_REVIEW"}, {"positions": [{"symbol": "RENDERUSDT"}]},
                    {"pending": {"symbol": "RENDERUSDT"}}, {"runtimeSha": "0" * 40},
                    {"lastAcceptedBySymbol": {"RENDERUSDT": 60}}):
            with self.subTest(bad=bad), self.assertRaises(ValueError), patch.object(
                cutover, "read_known_file", return_value=(meta, json.dumps({**local, **bad}).encode()),
            ):
                cutover.idle_volume_review_recovery(plan)

    def test_cutover_refuses_render_live_authority(self):
        for entries in (b"DISDEX_RENDER_INDEPENDENT_LIVE_CERTIFIED=true\0",
                        b"DISDEX_RENDER_INDEPENDENT_LIVE_CERTIFIED=false\0DISDEX_RENDER_INDEPENDENT_LIVE_CERTIFIED=1\0"):
            with self.subTest(entries=entries), self.assertRaisesRegex(ValueError, "IDLE_RENDER_MONITOR_ONLY_REQUIRED"), patch.object(
                Path, "read_bytes", return_value=entries,
            ):
                cutover.require_render_monitor_only(120)
        with patch.object(Path, "read_bytes", return_value=b"DISDEX_RENDER_INDEPENDENT_LIVE_CERTIFIED=false\0"):
            cutover.require_render_monitor_only(120)

if __name__ == "__main__":
    unittest.main()
