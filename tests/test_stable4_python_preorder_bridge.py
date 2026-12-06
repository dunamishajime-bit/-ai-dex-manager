import ast
import os
from pathlib import Path
import sys
import types
import unittest
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT / 'scripts'))
import disdex_stable4_preorder_bridge as bridge

class PythonOrderPathTests(unittest.TestCase):
 def _v52_class(self, permit, canonical=True):
  tree=ast.parse((ROOT / 'scripts/disdex_v52_aster_only_live_engine.py').read_text(encoding='utf8'))
  original=next(n for n in tree.body if isinstance(n,ast.ClassDef) and n.name=='V52AsterOnlyEngine')
  original.body=[n for n in original.body if isinstance(n,ast.FunctionDef) and n.name=='kill_switch'] or [ast.Pass()]
  hold={'active':True,'action':'HOLD_PROTECTED','scope':'GLOBAL'}
  class Legacy:
   def kill_switch(self):return hold
   def _verified_stable4_global_hold(self,payload):return canonical
  space={'legacy':types.SimpleNamespace(V52AsterOnlyEngine=Legacy),'stable4_permit_is_valid':lambda:permit}
  exec(compile(ast.fix_missing_locations(ast.Module(body=[original],type_ignores=[])),'<actual-V52-kill-switch>','exec'),space)
  instance=object.__new__(space['V52AsterOnlyEngine']);instance.live=True
  return instance,hold

 def test_only_exact_scoped_permit_can_pass_canonical_hold_without_editing_it(self):
  instance,hold=self._v52_class(True)
  self.assertIsNone(instance.kill_switch())
  self.assertEqual(hold,{'active':True,'action':'HOLD_PROTECTED','scope':'GLOBAL'})
  instance,hold=self._v52_class(False);self.assertIs(instance.kill_switch(),hold)
  instance,hold=self._v52_class(True,False);self.assertIs(instance.kill_switch(),hold)

 def test_v52_dd_refusal_is_known_to_be_before_order_and_retryable(self):
  tree=ast.parse((ROOT / 'scripts/disdex_v52_aster_only_live_engine.py').read_text(encoding='utf8'))
  klass=next(n for n in tree.body if isinstance(n,ast.ClassDef) and n.name=='V52AsterOnlyEngine')
  method=next(n for n in klass.body if isinstance(n,ast.FunctionDef) and n.name=='open_basis_position')
  def blocked():raise bridge.Stable4EntryBlocked('DD_EXCEEDED')
  space={'stable4_entry_readiness':blocked,'Stable4EntryBlocked':bridge.Stable4EntryBlocked}
  exec(compile(ast.fix_missing_locations(ast.Module(body=[method],type_ignores=[])),'<actual-V52-entry>','exec'),space)
  instance=types.SimpleNamespace(live=True,log=lambda *args,**kwargs:None)
  self.assertFalse(space['open_basis_position'](instance,'V11',{},1))
  self.assertTrue(instance._v52_last_entry_blocked_before_order)
 def test_missing_bridge_never_authorizes_new_exposure(self):
  with patch.dict(os.environ,{'DISDEX_STABLE4_DD_PREORDER_REQUIRED':'true'},clear=True):
   with self.assertRaisesRegex(RuntimeError,'BRIDGE'):
    bridge.prepare_signed_order('POST','/fapi/v3/order',{'symbol':'TSLAUSDT','side':'BUY','newClientOrderId':'stock-entry'})

 def test_protective_exit_survives_a_bridge_failure(self):
  with patch.dict(os.environ,{'DISDEX_STABLE4_DD_PREORDER_REQUIRED':'true'},clear=True):
   bridge.prepare_signed_order('POST','/fapi/v3/order',{'symbol':'TSLAUSDT','side':'SELL','reduceOnly':True,'newClientOrderId':'stock-exit'})

 def test_signed_gateway_invokes_bridge_before_nonce_or_signing(self):
  source=(ROOT / 'scripts/disdex_v13d_v11eq_stock_live_engine.py').read_text(encoding='utf8')
  tree=ast.parse(source);klass=next(n for n in tree.body if isinstance(n,ast.ClassDef) and n.name=='AsterClient')
  method=next(n for n in klass.body if isinstance(n,ast.FunctionDef) and n.name=='_signed')
  method.returns=None
  for arg in method.args.args:arg.annotation=None
  calls=[]
  def deny(*args):calls.append('preorder');raise RuntimeError('LOCAL_ENTRY_BLOCK')
  namespace={'prepare_stable4_signed_order':deny}
  exec(compile(ast.fix_missing_locations(ast.Module(body=[method],type_ignores=[])),'<actual-AsterClient._signed>','exec'),namespace)
  obj=types.SimpleNamespace(_signer=object(),_next_nonce=lambda:calls.append('nonce'))
  with self.assertRaisesRegex(RuntimeError,'LOCAL_ENTRY_BLOCK'):namespace['_signed'](obj,'POST','/fapi/v3/order',{})
  self.assertEqual(calls,['preorder'])

if __name__=='__main__':unittest.main()
