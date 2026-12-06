import importlib.util
import json
import os
import tempfile
from pathlib import Path, PurePosixPath
import sys
import unittest
from unittest.mock import patch
from contextlib import ExitStack

ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT/'scripts/ops/deploy'))
spec=importlib.util.spec_from_file_location('atomic_bundle',ROOT/'scripts/ops/deploy/disdex_runner_scoped_order_enable.py')
mod=importlib.util.module_from_spec(spec);spec.loader.exec_module(mod)
NOW=1800000000000
GOAL='8f987580-4c83-4838-b18f-92c4c2f256bf'

class AtomicBundleTests(unittest.TestCase):
 def states(self):
  return [dict(entry,unit='u-'+entry['runner'],pid=101,postActivationPid=102,
    postActivationNRestarts=0) for entry in mod.BUNDLE_ENTRIES]
 def permits(self,states):
  return [dict(schema=mod.BUNDLE_PERMIT_SCHEMA,runner=s['runner'],approvedSha=s['sourceSha'],
    planSha256=s['planSha256'],bundleActivationPlanSha256=mod.BUNDLE_PLAN_SHA256,
    approvalId=GOAL,killSwitchSha256='c'*64,issuedAt=NOW-1,expiresAt=NOW+1000) for s in states]
 def test_marker_binds_exact_six_current_child_permits(self):
  states=self.states();permits=self.permits(states)
  value=mod._build_bundle_activation(states,permits,approval_id=GOAL,hold_digest='c'*64,now_ms=NOW)
  self.assertEqual(len(value['runners']),6);self.assertNotIn('HYPE_TREND_LONG',str(value))
  for changes in ({'approvedSha':'b'*40},{'approvalId':'wrong'},{'expiresAt':NOW},{'bundleActivationPlanSha256':'f'*64}):
   bad=[dict(p) for p in permits];bad[0].update(changes)
   with self.assertRaisesRegex(ValueError,'BUNDLE_ACTIVATION_PERMIT_MISMATCH'):
    mod._build_bundle_activation(states,bad,approval_id=GOAL,hold_digest='c'*64,now_ms=NOW)
 def test_three_reads_of_one_tick_are_not_three_processing_cycles(self):
  states=self.states()
  with ExitStack() as stack:
   stack.enter_context(patch.object(mod,'_read_hold_for_source',return_value=({},b'hold','c'*64)))
   stack.enter_context(patch.object(mod,'_validate_shared_safety'))
   stack.enter_context(patch.object(mod,'_validate_live_dd_observer'))
   stack.enter_context(patch.object(mod,'_service_runtime_snapshot',return_value={'activeState':'active','subState':'running','pid':102,'nRestarts':0,'workingDirectory':str(mod.RELEASE_ROOT/mod.BUNDLE_SOURCE_SHA)}))
   stack.enter_context(patch.object(mod,'read_json',return_value=({},b'{}')))
   ticks=iter([NOW]*18)
   stack.enter_context(patch.object(mod,'validate_runner_heartbeat',side_effect=lambda *a,**kw:{'lastTickAt':next(ticks)}))
   venue=stack.enter_context(patch.object(mod,'_safe_flat_get'))
   with self.assertRaisesRegex(ValueError,'BUNDLE_THREE_REAL_PROCESSING_CYCLES'):
    mod._bundle_wait_real_processing_cycles(states,b'hold',max_polls=3,sleep_fn=lambda _:None)
   self.assertEqual(venue.call_count,1)
 def test_three_distinct_real_ticks_advance_all_six(self):
  states=self.states()
  with ExitStack() as stack:
   stack.enter_context(patch.object(mod,'_read_hold_for_source',return_value=({},b'hold','c'*64)))
   stack.enter_context(patch.object(mod,'_validate_shared_safety'))
   stack.enter_context(patch.object(mod,'_validate_live_dd_observer'))
   stack.enter_context(patch.object(mod,'_service_runtime_snapshot',return_value={'activeState':'active','subState':'running','pid':102,'nRestarts':0,'workingDirectory':str(mod.RELEASE_ROOT/mod.BUNDLE_SOURCE_SHA)}))
   stack.enter_context(patch.object(mod,'read_json',return_value=({},b'{}')))
   ticks=iter([NOW+i for i in range(3) for _ in range(6)])
   stack.enter_context(patch.object(mod,'validate_runner_heartbeat',side_effect=lambda *a,**kw:{'lastTickAt':next(ticks)}))
   venue=stack.enter_context(patch.object(mod,'_safe_flat_get'))
   value=mod._bundle_wait_real_processing_cycles(states,b'hold',max_polls=3,sleep_fn=lambda _:None)
   self.assertEqual(len(value),6);self.assertEqual(venue.call_count,3)
 def test_publisher_never_exposes_incomplete_or_overwrites_existing_marker(self):
  with tempfile.TemporaryDirectory() as root:
   path=Path(root)/'bundles'/'p.active.json'
   path.parent.mkdir()
   seen=[]
   def install(temp,raw):
    self.assertFalse(path.exists());temp.write_bytes(raw);seen.append(temp)
   original_open=os.open
   def directory_open(target,flags,*args,**kw):
    # Windows cannot open directory descriptors; the production fsync path is
    # covered unmodified on Linux CI. Only substitute its local descriptor.
    if os.name=='nt' and Path(target)==path.parent:return original_open(__file__,os.O_RDONLY)
    return original_open(target,flags,*args,**kw)
   with patch.object(mod.os,'open',side_effect=directory_open),patch.object(mod,'_bundle_activation_path',return_value=path),patch.object(mod,'trusted_dir'),patch.object(mod,'install_exact',side_effect=install),patch.object(mod.os,'fsync'):
    mod._publish_bundle_activation(path,b'complete')
    self.assertEqual(path.read_bytes(),b'complete')
    self.assertFalse(seen[0].exists())
    with self.assertRaisesRegex(ValueError,'BUNDLE_ALREADY_ACTIVATED'):
     mod._publish_bundle_activation(path,b'changed')
    self.assertEqual(path.read_bytes(),b'complete')

 def transaction(self,commit_error=False,precommit_error=False):
  import types
  with tempfile.TemporaryDirectory() as root, ExitStack() as stack:
   directory=Path(root);lock=directory/'lock';lock.touch()
   states=self.states()
   for state in states:
    d=directory/state['runner'];d.mkdir()
    state.update(sourceSha=mod.BUNDLE_SOURCE_SHA,planSha256='d'*64,scope=state['runner'],
      operation=state['runner']+'_SCOPED_ORDER_ENABLE',holdRaw=b'hold',hold={},
      killSwitchSha256='c'*64,tokenNonceSha256='e'*64,releaseRaw=b'source',
      permitModule=b'module',venue={})
    state['locations']={k:d/k for k in ['overlay_dir','dropin_dir','overlay_source','permit_module','env','dropin','permit','receipt','common']}
    state['locations']['release']=mod.RELEASE_ROOT/mod.BUNDLE_SOURCE_SHA
    state['locations']['overlay_dir'].mkdir();state['locations']['dropin_dir'].mkdir()
   marker=directory/'marker.json';installed=[]
   def install(path,raw):
    self.assertFalse(marker.exists(),'entry grant must not precede installation')
    path.write_bytes(raw);installed.append(path)
   def build(**kw):
    return dict(schema=mod.PERMIT_SCHEMA,runner=kw['runner'],approvedSha=kw['source_sha'],
      planSha256=kw['plan_sha256'],approvalId=GOAL,killSwitchSha256='c'*64,
      issuedAt=NOW,expiresAt=NOW+10000)
   def publish(path,raw):
    self.assertEqual(len(installed),36)
    path.write_bytes(raw)
    if commit_error:raise OSError('simulated directory fsync after visibility')
   if os.name=='nt':stack.enter_context(patch.dict(sys.modules,{'fcntl':types.SimpleNamespace(LOCK_EX=1,LOCK_NB=2,flock=lambda *a:None)}))
   values={'EXECUTION_LOCK':lock,'_bundle_preflight':lambda **kw:({'id':GOAL},states),
    '_issue_idle_r26_operational':lambda *a:{'status':'issuer-mocked'},
    '_recheck_bundle_approval':lambda *a:None,
    '_bundle_activation_path':lambda:marker,'_now_ms':lambda:NOW,
    '_migrate_flat_fet_state_if_needed':lambda **kw:{},
    '_migrate_v4_execution_lineage_if_needed':lambda **kw:{},
    'build_runner_permit':build,'build_common_kill_switch_overlay':lambda *a,**kw:b'overlay',
    'build_env':lambda **kw:b'env','build_dropin':lambda **kw:b'dropin',
    'trusted_dir':lambda *a,**kw:None,'install_exact':install,
    '_install_v96_permit_overlay':lambda *a:None,'systemctl':lambda *a:None,
    '_restart_service_and_wait':lambda *a,**kw:102,
    '_service_runtime_snapshot':lambda *a:{'activeState':'active','subState':'running','pid':102,'nRestarts':0},
    '_namespace_hash':lambda *a:mod.sha256(b'overlay'),
    '_read_hold_for_source':lambda *a:({},b'hold','c'*64),'validate_runner_permit':lambda *a,**kw:None,
    '_bundle_post_activation_audit':lambda **kw:{'status':'PASS','postActivationCycles':3,'runners':[]},
    '_bundle_wait_real_processing_cycles':lambda *a:[],
    '_publish_bundle_activation':publish,'_remove_exact':lambda p:p.unlink()}
   for key,value in values.items():stack.enter_context(patch.object(mod,key,value))
   if precommit_error:
    stack.enter_context(patch.object(mod,'_bundle_wait_real_processing_cycles',side_effect=ValueError('not progressing')))
    with self.assertRaisesRegex(ValueError,'not progressing'):
     mod._bundle_execute(approval_id=GOAL,run_id='123',token='unit-only',permit_module_path=directory/'module')
    self.assertFalse(marker.exists());self.assertFalse(any(p.exists() for p in installed))
   else:
    result=mod._bundle_execute(approval_id=GOAL,run_id='123',token='unit-only',permit_module_path=directory/'module')
    self.assertTrue(marker.exists());self.assertTrue(all(p.exists() for p in installed))
    expected='BUNDLE_COMMITTED_REQUIRES_POSTCOMMIT_AUDIT' if commit_error else 'STABLE4_RUNNER_BUNDLE_ORDER_ENABLE_INSTALLED_GLOBAL_HOLD_REMAINS_ACTIVE'
    self.assertEqual(result['status'],expected)
 def test_no_entry_grant_before_all_six_installed_and_audited(self):self.transaction()
 def test_precommit_failure_rolls_back_without_entry_grant(self):self.transaction(precommit_error=True)
 def test_visible_commit_never_removes_exit_protection_on_late_io_failure(self):self.transaction(commit_error=True)

if __name__=='__main__':unittest.main()
