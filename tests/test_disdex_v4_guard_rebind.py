import importlib
from pathlib import Path
import sys
import types
import unittest
from unittest.mock import MagicMock, patch

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts/ops/deploy"))
if sys.platform == "win32":
    sys.modules.setdefault("fcntl", types.SimpleNamespace(LOCK_EX=2, LOCK_SH=1, LOCK_NB=4, LOCK_UN=8))
guard = importlib.import_module("disdex_v4_guard_rebind")


class V4GuardConfigTest(unittest.TestCase):
    def test_render_only_binds_the_existing_launch_path(self):
        live = guard.live
        raw = (f"[Service]\nEnvironment=KEEP=yes\nExecStart=\n"
               f"ExecStart=/bin/sh -ec 'export DISDEX_RELEASE_SHA={live.SOURCE}; exec "
               f"{live.RELEASE}/node_modules/.bin/tsx scripts/v12-v4-production-runner.ts --daemon'\n").encode()
        changed = guard.render(raw)
        for key, value in guard.ASSIGNMENTS.items():
            flag = f" {key}={value}".encode()
            self.assertIn(flag, changed)
            changed = changed.replace(flag, b"", 1)
        self.assertEqual(changed.removesuffix(f"ReadWritePaths={guard.GUARD.parent}\n".encode()), raw)
        with self.assertRaisesRegex(ValueError, "V4_GUARD_LAUNCH_CHANGED"):
            guard.render(guard.render(raw))
        with self.assertRaisesRegex(ValueError, "V4_GUARD_LAUNCH_AMBIGUOUS"):
            guard.render(raw + b"ExecStart=/bin/true\n")

    def test_only_v4_owned_boot_artifact_changes(self):
        live = guard.live
        path = str(guard.DROPIN)
        before, after = "a" * 64, "b" * 64
        plan = {"runners": [
            {"scope": live.SCOPE, "sha": live.SOURCE, "unit": live.UNIT, "artifacts": [[path, before]]},
            {"scope": "HYPE_TREND_LONG", "artifacts": [["/verified-peer", "c" * 64]]},
        ]}
        result = guard.update_boot(plan, before, after)
        self.assertEqual(result["runners"][0]["artifacts"], [[path, after]])
        self.assertEqual(plan["runners"][0]["artifacts"], [[path, before]])
        self.assertEqual(result["runners"][1], plan["runners"][1])
        plan["runners"][1]["artifacts"].append([path, before])
        with self.assertRaisesRegex(ValueError, "V4_GUARD_BOOT_ARTIFACT_CHANGED"):
            guard.update_boot(plan, before, after)


    def test_restart_failure_restores_exact_plan_under_the_account_lease(self):
        live = guard.live
        state = {"MainPID": "123"}
        states = {live.SCOPE: state}
        local = ("ledger", "pending")
        files = {guard.DROPIN: ({"sha256": "a" * 64}, b"old-launch"), guard.BOOT: ({"sha256": "b" * 64}, b"old-boot")}
        acquire = MagicMock()
        account = MagicMock(spec=["assert_held"])
        acquire.return_value.__enter__.return_value = account
        before = {"runners": []}
        initial = {"observedAt": 1000}
        changed = {"runners": ["rendered"]}
        with (patch.object(live, "renewal_lease", acquire),
              patch.object(guard, "snapshot", return_value=(files, before, states)),
              patch.object(live, "flat_local_state", return_value=local),
              patch.object(live.gate, "_safe_flat_get", return_value=initial),
              patch.object(live.gate, "_now_ms", return_value=1000),
              patch.object(live.boot, "verify_units", return_value=states),
              patch.object(guard, "render", return_value=b"new-launch"),
              patch.object(guard, "update_boot", return_value=changed),
              patch.object(live, "save_recovery") as backup,
              patch.object(live, "quiescent", return_value=True),
              patch.object(live.gate, "systemctl", side_effect=[None, None, RuntimeError("startup-failed"), None, None, None]) as system,
              patch.object(live, "replace_verified") as replace,
              patch.object(live, "rollback") as rollback,
              patch.object(guard, "verify_configuration") as verify):
            with self.assertRaisesRegex(RuntimeError, "startup-failed"):
                guard.execute({}, "42", lambda: None)
            self.assertEqual(replace.call_count, 2)
            backup.assert_called_once()
            rollback.assert_called_once_with(files, {guard.DROPIN: b"new-launch", guard.BOOT: live.gate.canonical(changed)})
            self.assertEqual(verify.call_args.args[0], before)
            self.assertEqual(system.call_args_list[-1].args, ("start", live.UNIT))
            self.assertGreaterEqual(account.assert_held.call_count, 3)


if __name__ == "__main__":
    unittest.main()
