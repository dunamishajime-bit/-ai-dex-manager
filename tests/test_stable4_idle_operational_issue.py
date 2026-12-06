import importlib.util
import json
from pathlib import Path
from types import SimpleNamespace
import sys
import unittest
from unittest.mock import patch
from contextlib import ExitStack
ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT/'scripts/ops/deploy'))
spec=importlib.util.spec_from_file_location('idle_operational_root',ROOT/'scripts/ops/deploy/disdex_runner_scoped_order_enable.py')
mod=importlib.util.module_from_spec(spec);spec.loader.exec_module(mod)
GOAL='8f987580-4c83-4838-b18f-92c4c2f256bf'
class IdleOperationalRootTests(unittest.TestCase):
 def state(self):return {'runner':'IDLE_PRIORITY_SHORT','sourceSha':'a'*40,'planSha256':'b'*64,'holdRaw':b'hold','killSwitchSha256':'c'*64}
 def test_goal_claim_is_required_before_get_or_issuance(self):
  with patch.object(mod,'_safe_flat_get') as get,patch.object(mod.subprocess,'run') as run:
   with self.assertRaisesRegex(ValueError,'IDLE_OPERATIONAL_GOAL_CLAIM_REQUIRED'):mod._issue_idle_r26_operational(self.state(),{'id':GOAL},'123')
   get.assert_not_called();run.assert_not_called()
 def test_fresh_reads_safety_and_hold_precede_issuer_and_do_not_grant_orders(self):
  state=self.state();calls=[];approval={'id':GOAL,'goal':{},'goalActiveClaim':{'runId':'123'}}
  receipt={'status':'IDLE_R26_OPERATIONAL_CERTIFICATE_AND_OPERATOR_INSTALLED_NOT_ENTRY_PERMISSION','runtimeSha':'a'*40,'goalId':GOAL,'orderAuthority':False,'historicalBtCertification':'NOT_CERTIFIED'}
  def get(*a):calls.append('get');return {'observedAt':1800000000000+len(calls),'positions':0,'orders':0}
  def run(*a,**kw):
   calls.append('issue');request=json.loads(kw['input'])
   self.assertEqual(request['rootRunId'],'123');self.assertEqual(len(request['observations']),3)
   self.assertEqual(request['planSha256'],state['planSha256'])
   return SimpleNamespace(returncode=0,stdout=json.dumps(receipt),stderr='')
  with patch.object(mod,'root_immutable'),patch.object(mod,'_safe_flat_get',side_effect=get),patch.object(mod,'_validate_shared_safety',side_effect=lambda:calls.append('risk')),patch.object(mod,'_validate_live_dd_observer',side_effect=lambda *a:calls.append('dd')),patch.object(mod,'_read_hold_for_source',return_value=({},b'hold','c'*64)),patch.object(mod.subprocess,'run',side_effect=run):
   self.assertEqual(mod._issue_idle_r26_operational(state,approval,'123'),receipt)
  self.assertEqual(calls,['get','get','get','risk','dd','issue'])
 def test_live_launch_selects_r26_operational_with_exact_source_artifacts(self):
  from pathlib import PurePosixPath
  sha='a'*40
  with patch.object(mod,'RELEASE_ROOT',PurePosixPath('/home/deploy/disdex-trading/releases')):
   env,command=mod._live_runtime_contract(runner='IDLE_PRIORITY_SHORT',source_sha=sha,unit='idle.service')
  self.assertIn('Environment=DISDEX_STABLE4_IDLE_ENTRY_POLICY=R26',env)
  self.assertIn('Environment=DISDEX_IDLE_R26_CERTIFICATE_POLICY=OPERATIONAL_V3',env)
  self.assertIn(sha+'.r26-operational.json',command)
  self.assertNotIn('/operator-activation/current.json',command)
if __name__=='__main__':unittest.main()
