import importlib.util
import io
import hashlib
from pathlib import Path
import sys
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

if __name__=='__main__':unittest.main()
