import importlib.util
import io
import json
import hashlib
from pathlib import Path
import sys
import tempfile
from types import SimpleNamespace
import unittest
from unittest.mock import patch

ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT/'scripts/ops/deploy'))
spec=importlib.util.spec_from_file_location('accounting_root',ROOT/'scripts/ops/deploy/disdex_stable4_dd30_monitor_cutover.py')
mod=importlib.util.module_from_spec(spec);spec.loader.exec_module(mod)

class AccountingRootRouteTests(unittest.TestCase):
 def args(self):return ['root','--prepare-live-accounting','--target-sha','a'*40,'--plan','plan.json','--execution-plan-sha256',hashlib.sha256(b'{}').hexdigest(),'--approval-id','8b007d5a-f46c-4752-9f71-70d3967712c0','--run-id','123','--public-key','public.pem']
 def test_formal_route_verifies_token_before_accounting_can_be_prepared(self):
  calls=[]
  with patch.object(sys,'argv',self.args()),patch.object(sys,'stdin',io.StringIO('synthetic-unit-token')),patch.object(mod,'read_regular',return_value=b'{}'),patch.object(mod,'validate_plan'),patch.object(mod,'validate_token',side_effect=lambda *a:calls.append('auth')),patch.object(mod,'prepare_live_accounting_transaction',side_effect=lambda *a:calls.append('prepare'),create=True):
   self.assertEqual(mod.main(),0)
  self.assertEqual(calls,['auth','prepare'])
 def test_failed_authentication_performs_no_preparation(self):
  with patch.object(sys,'argv',self.args()),patch.object(sys,'stdin',io.StringIO('invalid')),patch.object(mod,'read_regular',return_value=b'{}'),patch.object(mod,'validate_plan'),patch.object(mod,'validate_token',side_effect=RuntimeError('AUTH_DENIED')),patch.object(mod,'prepare_live_accounting_transaction',create=True) as prepare:
   self.assertEqual(mod.main(),2);prepare.assert_not_called()
 def test_changed_plan_bytes_cannot_reuse_the_signed_plan_digest(self):
  with patch.object(sys,'argv',self.args()),patch.object(sys,'stdin',io.StringIO('invalid')),patch.object(mod,'read_regular',return_value=b'{"changed":true}'),patch.object(mod,'validate_plan'),patch.object(mod,'validate_token') as auth,patch.object(mod,'prepare_live_accounting_transaction') as prepare:
   self.assertEqual(mod.main(),2);auth.assert_not_called();prepare.assert_not_called()


class MonitorAccountingReadinessTests(unittest.TestCase):
 def setUp(self):
  self.target='a'*40
  self.units=mod.target_units(self.target)
  self.plan={'ordersEnabled':False,'sourceSha':self.target,
             'runners':{key:self.target for key in self.units}}
  self.pins={'runners':{key:{'serviceUnit':unit,'sha':self.target} for key,unit in self.units.items()}}
  self.pins['runners']['MARGIN_GUARD']={'serviceUnit':'margin.service'}
 def baseline_for(self, target=None):
  with tempfile.TemporaryDirectory() as directory:
   root=Path(directory)
   release=root/self.target
   release.mkdir()
   (release/'.disdex-release-sha').write_text(self.target+'\n',encoding='ascii')
   readers={mod.PINS:json.dumps(self.pins).encode(),mod.CURRENT_PLAN:json.dumps(self.plan).encode(),
            release/'.disdex-release-sha':(self.target+'\n').encode()}
   with patch.object(mod.os,'geteuid',return_value=0,create=True),patch.object(mod,'BASE',root),patch.object(mod,'read_regular',side_effect=lambda path,*size:readers[path]),patch.object(mod,'hold_snapshot',return_value=(b'hold',{},mod.HOLD_DIGEST)),patch.object(mod,'assert_single_shared_risk_writer'),patch.object(mod,'validate_shared_files'),patch.object(mod,'unit_state',return_value=('active','running')),patch.object(mod,'signed_get',side_effect=[('1','flat'),('2','flat'),('3','flat')]) as gets,patch.object(mod,'read_json',return_value={}):
    result=mod.baseline(target or self.target,{},accounting_generation=True)
    self.assertEqual(gets.call_count,3)
    return result
 def test_accounting_reads_the_running_exact_monitor_generation(self):
  self.assertEqual(self.baseline_for()[5],self.units)
 def test_accounting_rejects_mismatched_plan_source(self):
  self.plan['sourceSha']='b'*40
  with self.assertRaisesRegex(mod.ContractError,'ACCOUNTING_MONITOR_PLAN_MISMATCH'):
   self.baseline_for()
 def test_accounting_requires_current_units_to_be_active(self):
  unit=self.units['V12_V4']
  contract=f'/home/deploy/disdex-trading/releases/{self.target} --monitor-only --daemon'
  with patch.object(mod,'unit_property',side_effect=lambda unit,prop:'loaded' if prop=='LoadState' else str(mod.BASE/self.target)),patch.object(mod,'unit_active',return_value=True),patch.object(mod,'run',return_value=contract):
   mod.validate_target_unit(unit,self.target,'V12_V4',expect_active=True)
   with self.assertRaisesRegex(mod.ContractError,'TARGET_UNIT_ALREADY_ACTIVE'):
    mod.validate_target_unit(unit,self.target,'V12_V4')

class SignedReadBudgetTests(unittest.TestCase):
 def result(self, status, message=None):
  return SimpleNamespace(returncode=1 if message else 0,
      stdout='' if message else json.dumps({'status':'ASTER_READONLY_ACCOUNT_DIAGNOSTIC_PASS',
       'observedAt':10,'positions':[],'openOrders':[],'ordersSent':0,'cancelsSent':0,'positionChangesSent':0}),
      stderr=json.dumps({'status':'ASTER_READONLY_ACCOUNT_DIAGNOSTIC_FAIL_CLOSED','message':message}) if message else '')
 def checked_read(self, results, budget, expected_error=None):
  sha='a'*40
  with tempfile.TemporaryDirectory() as directory:
   root=Path(directory)
   (root/sha).mkdir()
   pins={'runners':{'V12_V4':{'sha':sha,'serviceUnit':f'disdex-v12-v4@{sha}.service'}}}
   with patch.object(mod,'BASE',root),patch.object(mod,'read_json',side_effect=lambda path:pins if path==mod.PINS else budget),patch.object(mod.subprocess,'run',side_effect=results) as calls,patch.object(mod.time,'sleep') as sleep:
    if expected_error:
     with self.assertRaisesRegex(mod.ContractError,expected_error):
      mod.signed_get()
    else:
     self.assertEqual(mod.signed_get()[0],'10')
    return calls.call_count,sleep.call_count
 def test_queue_saturation_waits_without_changing_the_shared_budget(self):
  self.assertEqual(self.checked_read([self.result(1,'ASTER_GLOBAL_RATE_BUDGET_SATURATED:4500'),self.result(0)],{}),(2,1))
 def test_active_venue_cooldown_is_fail_closed(self):
  self.assertEqual(self.checked_read([self.result(1,'ASTER_GLOBAL_RATE_BUDGET_SATURATED:120000')],
    {'cooldownUntil':9_999_999_999_999,'lastRateLimitStatus':418},'SIGNED_ASTER_GET_COOLDOWN'),(1,0))
 def test_authentication_failure_is_never_retried(self):
  self.assertEqual(self.checked_read([self.result(1,'signed authentication rejected')],{},
    'SIGNED_ASTER_GET_FAILED'),(1,0))

if __name__=='__main__':unittest.main()
