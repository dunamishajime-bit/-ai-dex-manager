import importlib.util
from pathlib import Path
import unittest
from unittest.mock import patch, call

spec=importlib.util.spec_from_file_location("dd_prepare",Path(__file__).resolve().parents[1]/"scripts/ops/deploy/disdex_stable4_live_dd_prepare.py")
mod=importlib.util.module_from_spec(spec)
spec.loader.exec_module(mod)

class WriterIdentityTests(unittest.TestCase):
 def test_current_spec_starts_the_writer_directly_in_the_lock_holding_pid(self):
  value=mod.writer_unit("a"*40)
  self.assertIn("flock --no-fork --exclusive --nonblock",value)
  self.assertIn("/usr/bin/node --import tsx scripts/disdex-stable4-live-dd-writer.ts --daemon",value)
  self.assertNotIn("tsx/dist/cli.mjs",value)
  old=mod.writer_unit("a"*40,legacy_cli=True)
  self.assertIn("node_modules/tsx/dist/cli.mjs",old)
 def test_only_the_exact_previous_inactive_unit_can_be_migrated(self):
  sha="a"*40
  old=mod.writer_unit(sha,legacy_cli=True).encode()
  self.assertTrue(mod.is_writer_unit_upgrade(old,sha,"inactive",0))
  self.assertFalse(mod.is_writer_unit_upgrade(mod.writer_unit(sha).encode(),sha,"active",110))
  for raw,active,pid in [(old,"active",119),(old,"inactive",119),(old+b"# unrelated","inactive",0),(old.replace(b"a"*40,b"b"*40),"inactive",0)]:
   with self.assertRaisesRegex(RuntimeError,"DD_WRITER_RELEASE_MIGRATION_REQUIRED"):
    mod.is_writer_unit_upgrade(raw,sha,active,pid)

 def test_verified_get_only_writer_is_enabled_without_restarting_it(self):
  sha="a"*40
  with patch.object(mod, "read_current_writer_unit", return_value=mod.writer_unit(sha).encode()), \
       patch.object(mod, "run", side_effect=["110\n", "\n", "", "enabled\n"]) as command:
   mod.enable_observed_writer(sha,110)
  self.assertEqual(command.call_args_list,[
   call("/usr/bin/systemctl","show",mod.UNIT,"--property=MainPID","--value"),
   call("/usr/bin/systemctl","show",mod.UNIT,"--property=DropInPaths","--value"),
   call("/usr/bin/systemctl","enable",mod.UNIT),
   call("/usr/bin/systemctl","is-enabled",mod.UNIT),
  ])

 def test_another_pid_or_unknown_dropin_cannot_be_enabled(self):
  sha="a"*40
  for output in [["0\n"],["110\n","unexpected.conf\n"]]:
   with patch.object(mod, "read_current_writer_unit", return_value=mod.writer_unit(sha).encode()), \
        patch.object(mod, "run", side_effect=output) as command:
    with self.assertRaisesRegex(RuntimeError,"DD_WRITER_BOOT_IDENTITY_CHANGED"):
     mod.enable_observed_writer(sha,110)
   self.assertFalse(any("enable" in c.args for c in command.call_args_list))

 def test_restore_refuses_to_create_or_move_the_existing_baseline(self):
  sha="a"*40
  different={"schema":"stable4-live-baseline/v1","releaseSha":"b"*40,
             "ownerGoalId":"goal","atMs":100}
  with patch.object(mod,"read_current_writer_unit",return_value=mod.writer_unit(sha).encode()), \
       patch.object(mod,"_trusted_source",return_value=mod.json.dumps(different).encode()), \
       patch.object(mod,"run") as command:
   with self.assertRaisesRegex(RuntimeError,"DD_RESTORE_BASELINE_MISMATCH"):
    mod.restore_existing_live_accounting(sha,"goal")
  command.assert_not_called()

if __name__=="__main__":
 unittest.main()
