import importlib.util
import json
from pathlib import Path
from types import SimpleNamespace
import sys
import unittest
from unittest.mock import patch
ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT/'scripts/ops/deploy'))
spec=importlib.util.spec_from_file_location('strict_flat_get',ROOT/'scripts/ops/deploy/disdex_runner_scoped_order_enable.py')
mod=importlib.util.module_from_spec(spec);spec.loader.exec_module(mod)
NOW=1800000000000
class StrictFlatGetTests(unittest.TestCase):
 def get(self,update=None,missing=()):
  value={'status':'ASTER_READONLY_ACCOUNT_DIAGNOSTIC_PASS','observedAt':NOW-1,
   'positions':[],'openOrders':[],'ordersSent':0,'cancelsSent':0,'positionChangesSent':0}
  value.update(update or {})
  for key in missing:value.pop(key,None)
  output=SimpleNamespace(returncode=0,stdout=json.dumps(value),stderr='')
  with patch.object(mod,'wait_for_aster_rate_budget_quiet'),patch.object(mod,'_now_ms',return_value=NOW),patch.object(mod.subprocess,'run',return_value=output) as run:
   result=mod._safe_flat_get(Path('/immutable/release'))
   command=run.call_args.args[0][-1]
   self.assertIn('DISDEX_ACCOUNT_LOCK_PATH=/var/lib/disdex/shared/account-order.lock',command)
   self.assertIn('DISDEX_ASTER_GLOBAL_RATE_BUDGET_PATH=/var/lib/disdex/shared/aster-rate-budget.json',command)
   return result
 def test_explicit_signed_flat_arrays_and_fresh_time_pass(self):
  self.assertEqual(self.get(),{'observedAt':NOW-1,'positions':0,'orders':0})
 def test_absent_or_null_data_is_never_inferred_to_be_flat(self):
  for name in ['positions','openOrders']:
   for update,missing in [({},[name]),({name:None},[]),({name:False},[])]:
    with self.assertRaisesRegex(ValueError,'ASTER_SIGNED_GET_SHAPE_INVALID'):self.get(update,missing)
 def test_missing_future_or_old_time_is_not_fresh(self):
  for stamp in [None,True,NOW+1,NOW-120001,0]:
   with self.assertRaisesRegex(ValueError,'ASTER_SIGNED_GET_TIMESTAMP_INVALID'):self.get({'observedAt':stamp})
 def test_live_positions_orders_or_mutation_counters_block(self):
  for update in [{'positions':[{'symbol':'HYPEUSDT'}]},{'openOrders':[{}]},{'ordersSent':1},{'cancelsSent':1},{'positionChangesSent':1}]:
   with self.assertRaises(ValueError):self.get(update)
if __name__=='__main__':unittest.main()
