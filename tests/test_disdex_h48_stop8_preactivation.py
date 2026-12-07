import unittest
from types import SimpleNamespace
from unittest.mock import call, patch

from scripts.ops.deploy import disdex_h48_stop8_preactivation as stage


SHA = "a" * 40
OLD = "b" * 40
PLAN = "c" * 64


class H48PreactivationTest(unittest.TestCase):
    def test_journal_bootstrap_keeps_root_filesystem_readonly_and_gives_tsx_private_tmp(self):
        with patch.object(stage, "native_dropin", return_value=["/usr/bin/node"]), \
             patch.object(stage.subprocess, "run", return_value=SimpleNamespace(returncode=1)) as run:
            with self.assertRaisesRegex(ValueError, "H48_SIGNED_JOURNAL_INITIALIZATION_FAILED"):
                stage.initialize_journal(SHA, PLAN)
        self.assertIn("--property=ProtectSystem=strict", run.call_args.args[0])
        self.assertIn("--property=PrivateTmp=yes", run.call_args.args[0])
        self.assertIn(f"--property=BindReadOnlyPaths={stage.gate.H48_RUNTIME_EVIDENCE_ROOT}:{stage.gate.H48_PRIVATE_EVIDENCE_ROOT}",
                      run.call_args.args[0])

    def test_native_tick_requires_current_process_and_completed_native_cycle(self):
        unit = f"disdex-hype-long@{SHA}.service"
        tick = {
            "schema": "disdex-runner-tick/v1", "runnerId": "HYPE_TREND_LONG",
            "runtimeSha": SHA, "expectedSha": SHA, "serviceUnit": unit,
            "workingDirectory": str(stage.gate.RELEASE_ROOT / SHA),
            "mainPid": 321, "tickStartedAt": 1_000, "tickCompletedAt": 1_004,
            "status": "RESEARCH_RECORDED", "newOrdersAllowed": False,
        }
        group = f"0::/system.slice/{unit}\n".encode()
        self.assertEqual(stage.attest_tick(tick, SHA, 1_000, 1_005, group, group), 1_004)
        for changed in (
            {"tickStartedAt": 999}, {"tickCompletedAt": 1_006}, {"runtimeSha": OLD},
            {"status": "HOLD_PROTECTED"}, {"newOrdersAllowed": True}, {"ordersSent": 1},
        ):
            with self.subTest(changed=changed):
                self.assertIsNone(stage.attest_tick({**tick, **changed}, SHA, 1_000, 1_005, group, group))
        self.assertIsNone(stage.attest_tick(tick, SHA, 1_000, 1_005, group, b"0::/other\n"))

    def test_incompatible_v4_blocks_every_hype_mutation(self):
        with patch.object(stage, "check_readiness", side_effect=ValueError("H48_COMPATIBLE_V4_NOT_RUNNING")), \
             patch.object(stage.gate, "systemctl") as systemctl:
            with self.assertRaisesRegex(ValueError, "H48_COMPATIBLE_V4_NOT_RUNNING"):
                stage.preactivate(SHA, PLAN, {})
            systemctl.assert_not_called()

    def test_active_predecessor_v4_cannot_satisfy_repaired_release_pin(self):
        with patch.object(stage, "active_units", return_value={f"disdex-v12-v4@{OLD}.service"}), \
             patch.object(stage, "running_snapshot") as running:
            with self.assertRaisesRegex(ValueError, "H48_COMPATIBLE_V4_SHA_MISMATCH"):
                stage.check_readiness(SHA, PLAN, {"sourceSha": SHA})
            running.assert_not_called()

    def test_three_actual_cycles_leave_native_active_and_grant_absent(self):
        with patch.object(stage, "check_readiness", return_value="d" * 64), \
             patch.object(stage, "verify_hype_units"), patch.object(stage.gate, "prepare_h48_runtime_evidence"), \
             patch.object(stage, "initialize_journal"), \
             patch.object(stage, "wait_cycles", return_value=[1000, 16000, 31000]), \
             patch.object(stage, "require_no_permit"), patch.object(stage, "assert_inactive"), \
             patch.object(stage.gate, "systemctl") as systemctl:
            receipt = stage.preactivate(SHA, PLAN, {})
        self.assertEqual(receipt["completedCycleTimestamps"], [1000, 16000, 31000])
        self.assertFalse(receipt["ordersEnabled"])
        self.assertFalse(receipt["orderPermitIssued"])
        self.assertEqual(systemctl.call_args_list, [
            call("stop", stage.shadow_unit()), call("start", stage.hype_unit(SHA)),
        ])

    def test_failure_restores_only_previous_hype_unit_when_candidate_stopped(self):
        with patch.object(stage, "check_readiness", return_value="d" * 64), \
             patch.object(stage, "verify_hype_units"), patch.object(stage.gate, "prepare_h48_runtime_evidence"), \
             patch.object(stage, "initialize_journal"), \
             patch.object(stage, "wait_cycles", side_effect=ValueError("H48_NATIVE_CYCLES_TIMEOUT")), \
             patch.object(stage, "require_no_permit"), patch.object(stage, "assert_inactive"), \
             patch.object(stage, "active_units", return_value=set()), \
             patch.object(stage.gate, "systemctl") as systemctl:
            with self.assertRaisesRegex(ValueError, "H48_NATIVE_CYCLES_TIMEOUT"):
                stage.preactivate(SHA, PLAN, {})
        self.assertEqual(systemctl.call_args_list, [
            call("stop", stage.shadow_unit()), call("start", stage.hype_unit(SHA)),
            call("stop", stage.hype_unit(SHA)), call("start", stage.shadow_unit()),
        ])

    def test_repeated_heartbeat_does_not_prove_three_cycles(self):
        with patch.object(stage, "read_tick", side_effect=[15000, 15000, 15000, 30000, 45000]) as read, \
             patch.object(stage, "running_snapshot", return_value=(301, 0)), \
             patch.object(stage, "require_no_permit"), patch.object(stage, "assert_inactive"), \
             patch.object(stage, "current_hold_digest", return_value="d" * 64), \
             patch.object(stage.time, "sleep"):
            self.assertEqual(stage.wait_cycles(SHA, 1, "d" * 64), [15000, 30000, 45000])
        self.assertEqual(read.call_count, 5)

    def test_changed_hold_aborts_before_any_further_cycle(self):
        with patch.object(stage, "running_snapshot", return_value=(301, 0)), \
             patch.object(stage, "require_no_permit"), patch.object(stage, "assert_inactive"), \
             patch.object(stage, "current_hold_digest", return_value="e" * 64), \
             patch.object(stage, "read_tick") as read:
            with self.assertRaisesRegex(ValueError, "H48_NATIVE_GLOBAL_HOLD_MISMATCH"):
                stage.wait_cycles(SHA, 1, "d" * 64)
            read.assert_not_called()
