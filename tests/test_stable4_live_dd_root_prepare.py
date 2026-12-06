import importlib.util
from pathlib import Path
import unittest

path=Path(__file__).resolve().parents[1] / 'scripts/ops/deploy/disdex_stable4_live_dd_prepare.py'
spec=importlib.util.spec_from_file_location('dd_prepare',path);mod=importlib.util.module_from_spec(spec);spec.loader.exec_module(mod)

class RootDdPreparationTests(unittest.TestCase):
 def test_writer_is_one_readonly_get_process_under_a_lifetime_kernel_lock(self):
  sha='a'*40;unit=mod.writer_unit(sha)
  self.assertIn('/usr/bin/flock --no-fork --exclusive --nonblock',unit)
  self.assertIn('/run/disdex-stable4-live-dd/writer.lock',unit)
  self.assertIn('/releases/'+sha+'/node_modules/tsx/dist/cli.mjs',unit)
  self.assertIn('scripts/disdex-stable4-live-dd-writer.ts --daemon',unit)
  self.assertIn('DISDEX_STABLE4_DD_WRITER_KERNEL_LOCK_REQUIRED=true',unit)
  self.assertIn('Restart=on-failure',unit)
  self.assertNotIn('KillSwitch',unit)
  self.assertNotIn('order-enable.json',unit)

 def test_source_and_goal_injection_never_enter_a_systemd_command(self):
  for sha in ['', 'a'*39, '../release', 'a'*40+';id']:
   with self.assertRaises(RuntimeError):mod.writer_unit(sha)

 def test_three_distinct_real_marks_and_same_pid_are_required(self):
  now=1800000000000
  def mark(t):return {'schema':'stable4-cumulative-dd-ledger/v1','state':{'releaseSha':'a'*40,'updatedAt':t},'liveEvidence':{'source':'SIGNED_LIVE_ACCOUNT_MTM_SINCE_BASELINE','status':'RECONCILED','writerPid':123}}
  self.assertEqual(mod.validate_writer_mark(mark(now),'a'*40,123,now),now)
  for change in [lambda m:m['liveEvidence'].update(status='UNRECONCILED'),lambda m:m['liveEvidence'].update(writerPid=124),lambda m:m['state'].update(updatedAt=now-120001),lambda m:m['state'].update(updatedAt=now+1)]:
   x=mark(now);change(x)
   with self.assertRaises(RuntimeError):mod.validate_writer_mark(x,'a'*40,123,now)

if __name__=='__main__':unittest.main()
