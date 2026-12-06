import importlib.util
from pathlib import Path
import unittest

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

if __name__=="__main__":
 unittest.main()
