import json
from pathlib import Path
import sys
from types import ModuleType
import unittest
from unittest.mock import MagicMock, call, patch

from disdex_aster_capacity_unit_plan import bind_q102_owner

if sys.platform == "win32":
    # Production uses Linux fcntl. Windows unit tests exercise only the
    # transaction called after the protected workflow has acquired the lock.
    sys.modules.setdefault("fcntl", ModuleType("fcntl"))
import disdex_fet_q102_pin_repair as repair


FET = "a" * 40
Q102 = "b" * 40
ENTRYPOINT = f"/home/deploy/disdex-trading/releases/{FET}/node_modules/.bin/tsx scripts/disdex-fet-brk48-live-runner.ts --daemon"
DROPIN = (f"[Service]\nEnvironment=FET_BRK48_LIVE_ENABLED=true\nExecStart=\n"
          f"ExecStart=/bin/sh -ec 'export DISDEX_RUNTIME_SHA={FET}; exec {ENTRYPOINT}'\n").encode()


class FetPeerPinTest(unittest.TestCase):
    def test_independent_pin_overrides_environment_file_at_launch(self):
        result = bind_q102_owner(DROPIN, FET, Q102)
        assignment = f"DISDEX_Q102_RUNTIME_SHA={Q102}".encode()
        self.assertIn(b"Environment=" + assignment + b"\n", result)
        self.assertIn(b" " + assignment + b"; exec " + ENTRYPOINT.encode(), result)
        self.assertEqual(result.replace(b"Environment=" + assignment + b"\n", b"")
                         .replace(b" " + assignment, b""), DROPIN)
        self.assertEqual(bind_q102_owner(result, FET, Q102), result)

    def test_updates_both_assignments_when_the_q102_release_changes(self):
        old = bind_q102_owner(DROPIN, FET, FET)
        self.assertEqual(bind_q102_owner(old, FET, Q102), bind_q102_owner(DROPIN, FET, Q102))

    def test_rejects_malformed_sha_duplicate_command_and_wrong_release(self):
        for raw, source, peer in ((DROPIN, FET, "wrong"), (DROPIN, Q102, FET),
                                  (DROPIN + DROPIN, FET, Q102)):
            with self.subTest(source=source, peer=peer), self.assertRaises(ValueError):
                bind_q102_owner(raw, source, peer)

    def test_rejects_partial_or_inconsistent_binding(self):
        with self.assertRaises(ValueError):
            bind_q102_owner(DROPIN + f"Environment=DISDEX_Q102_RUNTIME_SHA={FET}\n".encode(), FET, Q102)

    def test_boot_successor_changes_only_the_fet_dropin_hash(self):
        path = Path("/system/fet.conf")
        fet = {"scope": repair.FET, "sha": FET, "artifacts": [[str(path), repair.gate.sha256(DROPIN)],
                                                               ["permit.json", "untouched"]]}
        q102 = {"scope": repair.Q102, "sha": Q102, "artifacts": [["peer.json", "untouched"]]}
        old = {"runners": [fet, q102], "holdSha256": "unchanged"}
        dropin, raw = repair.propose(old, fet, q102, path, DROPIN)
        self.assertEqual(json.loads(raw), {**old, "runners": [
            {**fet, "artifacts": [[str(path), repair.gate.sha256(dropin)], ["permit.json", "untouched"]]}, q102,
        ]})
        self.assertEqual(fet["artifacts"][0][1], repair.gate.sha256(DROPIN))

    def test_failed_readback_restores_boot_pin_and_dropin_under_lease(self):
        path = Path("/system/fet.conf")
        plan_path = Path("/boot/plan.json")
        plan_raw = b"old boot"
        plan_next = b"new boot"
        plan_old_sha = repair.gate.sha256(plan_raw)
        plan_next_sha = repair.gate.sha256(plan_next)
        dropin_meta = {"sha256": repair.gate.sha256(DROPIN)}
        plan_meta = {"sha256": plan_old_sha}
        fet = {"scope": repair.FET, "sha": FET, "unit": "only-fet.service",
               "artifacts": [[str(path), dropin_meta["sha256"]]]}
        q102 = {"scope": repair.Q102, "sha": Q102, "unit": "q102.service"}
        states = {repair.FET: {"MainPID": "1001"}, repair.Q102: {"MainPID": "1003"}}
        v4 = {"sha": "c" * 40}
        new_dropin = bind_q102_owner(DROPIN, FET, Q102)
        preflight = ({}, states, fet, q102, v4, path, new_dropin, plan_next, {"observedAt": 100})
        session = MagicMock()
        session.__enter__.return_value = MagicMock(spec=("assert_held", "release"))
        with (patch.object(repair, "account_lease", return_value=session) as account,
              patch.object(repair, "preflight", return_value=preflight),
              patch.object(repair, "read_known_file", side_effect=[(dropin_meta, DROPIN), (plan_meta, plan_raw)]),
              patch.object(repair.gate, "install_exact"),
              patch.object(repair, "restore_one") as restore,
              patch.object(repair.boot, "sysctl") as systemctl,
              patch.object(repair.boot, "run_state", return_value={"MainPID": "0"}),
              patch.object(repair.boot, "now", return_value=100),
              patch.object(repair.boot, "load_plan"),
              patch.object(repair.boot, "verify_units"),
              patch.object(repair.boot, "verify_shared"),
              patch.object(repair.boot, "digest", return_value=plan_next_sha),
              patch.object(repair, "wait_for_pid", return_value={"MainPID": "1002"}),
              patch.object(repair, "process_environment", return_value={})):
            with self.assertRaisesRegex(RuntimeError, "FET_Q102_EFFECTIVE_PIN_NOT_APPLIED"):
                repair.execute(plan_path, plan_old_sha, plan_next_sha, "1", v4)
        self.assertEqual(restore.call_args_list, [call(path, new_dropin, dropin_meta),
                         call(plan_path, plan_next, plan_meta), call(path, DROPIN, dropin_meta),
                         call(plan_path, plan_raw, plan_meta)])
        for operation in systemctl.call_args_list:
            self.assertTrue(operation in (call("stop", "only-fet.service"), call("daemon-reload"),
                                          call("start", "--no-block", "only-fet.service")))
        account.assert_called_once_with(v4["sha"], "1")
        account.return_value.__enter__.return_value.release.assert_called_once_with()


if __name__ == "__main__":
    unittest.main()
