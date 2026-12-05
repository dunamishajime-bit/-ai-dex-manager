import importlib.util
from pathlib import Path
import unittest


MODULE_PATH = Path(__file__).with_name("deploy") / "disdex_monitor_supervisor_repair.py"
SPEC = importlib.util.spec_from_file_location("monitor_supervisor_repair", MODULE_PATH)
MODULE = importlib.util.module_from_spec(SPEC)
assert SPEC and SPEC.loader
SPEC.loader.exec_module(MODULE)


TARGET = "b4d614f9a74b933308e72318df3b6b3aadde5d26"
SHARED = "2737c30e1f6d014d24a2c6d025e7f91332bf7962"
MARGIN = "7688ed7c93a1918d8b44837339b7da5584a868f5"


def pins():
    names = {
        "V12_V4": "disdex-v12-v4",
        "PENGU_V8": "disdex-pengu-dual-ls-v2",
        "QUALITY102_CAUSAL_V1": "disdex-quality102-causal-v1",
        "V52": "disdex-v52-aster-only",
        "FET_BRK48_RESIDUAL": "disdex-fet-brk48",
        "IDLE_PRIORITY_SHORT": "disdex-idle-priority-short",
        "HYPE_TREND_LONG": "disdex-hype-long",
    }
    result = {
        key: {
            "sha": TARGET,
            "releaseRoot": f"/home/deploy/disdex-trading/releases/{TARGET}",
            "serviceUnit": f"{prefix}@{TARGET}.service",
            "monitorOnly": True,
        }
        for key, prefix in names.items()
    }
    result["SHARED_CRYPTO_RISK"] = {
        "sha": SHARED,
        "releaseRoot": f"/home/deploy/disdex-trading/releases/{SHARED}",
        "serviceUnit": f"disdex-shared-crypto-risk@{SHARED}.service",
    }
    result["MARGIN_GUARD"] = {
        "sha": MARGIN,
        "releaseRoot": f"/home/deploy/disdex-trading/releases/{MARGIN}",
        "serviceUnit": f"disdex-v12-v52-margin-guard@{MARGIN}.service",
    }
    return result


class MonitorSupervisorRepairTests(unittest.TestCase):
    def test_target_pins_and_safety_pins_are_separate(self):
        source = MODULE_PATH.read_text(encoding="utf-8")
        self.assertIn('runner_pins = pins["runners"]', source)
        rendered = MODULE.build_watchdog_env(TARGET, {"runners": pins()})
        self.assertIn(f"DISDEX_WATCHDOG_EXPECTED_SHA={TARGET}", rendered)
        self.assertIn(f"DISDEX_WATCHDOG_Q102_EXPECTED_SHA={TARGET}", rendered)
        self.assertIn("DISDEX_WATCHDOG_MODE=MONITOR_ONLY", rendered)
        self.assertIn(f"DISDEX_WATCHDOG_SHARED_RISK_EXPECTED_SHA={SHARED}", rendered)
        self.assertIn(f"DISDEX_WATCHDOG_MARGIN_GUARD_EXPECTED_SHA={MARGIN}", rendered)

    def test_dropins_reset_stale_environment_and_execstart(self):
        watchdog = MODULE.build_watchdog_dropin(TARGET)
        health = MODULE.build_health_dropin(TARGET)
        self.assertIn("EnvironmentFile=\nEnvironmentFile=/etc/disdex/current-runtime/", watchdog)
        self.assertIn(f"{TARGET}.watchdog.env", watchdog)
        self.assertIn(f"/home/deploy/disdex-trading/releases/{TARGET}/scripts/ops/root/disdex-runner-watchdog-current.mjs", watchdog)
        self.assertIn(f"{TARGET}.health-snapshot.env", health)
        self.assertIn(f"/home/deploy/disdex-trading/releases/{TARGET}/scripts/ops/root/disdex-runner-health-snapshot-current.mjs", health)

    def test_health_env_binds_monitor_mode_and_sha_scoped_observations(self):
        rendered = MODULE.build_health_env(TARGET, {"runners": pins()})
        self.assertIn("DISDEX_HEALTH_SNAPSHOT_MODE=MONITOR_ONLY", rendered)
        self.assertIn(f"DISDEX_HEALTH_SNAPSHOT_MONITOR_ROOT=/var/lib/disdex/stable4-dd30-monitor/{TARGET}", rendered)
        self.assertIn("/var/lib/disdex/runner-health/ticks/quality102-causal-v1.json", rendered)
        self.assertIn(f"/var/lib/disdex/stable4-dd30-monitor/{TARGET}/fet/shadow.json", rendered)
        self.assertIn("/var/lib/disdex/runner-health/ticks/idle-priority-short.json", rendered)
        self.assertNotIn(f"/var/lib/disdex/stable4-dd30-monitor/{TARGET}/idle/state.json", rendered)

    def test_monitor_only_plan_is_required(self):
        MODULE.validate_monitor_only_plan({"sourceSha": TARGET, "ordersEnabled": False})
        with self.assertRaises(MODULE.RepairError):
            MODULE.validate_monitor_only_plan({"sourceSha": TARGET, "ordersEnabled": True})

    def test_signed_goal_and_repair_plan_hashes_are_separate(self):
        source = MODULE_PATH.read_text(encoding="utf-8")
        self.assertIn('parser.add_argument("--repair-plan-sha256")', source)
        self.assertIn("repair_plan_sha256 = args.repair_plan_sha256 or args.execution_plan_sha256", source)
        self.assertIn("args.execution_plan_sha256,", source)

    def test_audit_alert_is_successful_service_execution(self):
        dropin = MODULE.build_audit_dropin()
        self.assertIn("SuccessExitStatus=2", dropin)
        self.assertIn("# ALERT remains in journal", dropin)


if __name__ == "__main__":
    unittest.main()

