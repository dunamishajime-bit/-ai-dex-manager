import ast
import os
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import patch
ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT / 'scripts'))
import disdex_aster_shared_nonce as nonce

class PythonSharedNonceTests(unittest.TestCase):
 def test_same_scope_across_instances_is_monotonic_at_identical_clock(self):
  with patch.dict(os.environ,{},clear=True):
   first=nonce.next_signer_nonce('0x'+'11'*20,now_ms=1800000000000)
   second=nonce.next_signer_nonce('0x'+'11'*20,now_ms=1800000000000)
   self.assertGreater(second,first)
   self.assertEqual(nonce.next_signer_nonce('0x'+'22'*20,now_ms=1800000000000),1800000000000000)

 def test_python_gateway_and_ts_gateway_use_identical_locked_persistence_program(self):
  source=(ROOT / 'lib/aster-shared-nonce.ts').read_text(encoding='utf8')
  reviewed=source.split('const PYTHON = String.raw`')[1].split('`;')[0]
  self.assertEqual(nonce._NONCE_SCRIPT,reviewed)

 @unittest.skipUnless(sys.platform=='linux','kernel flock is verified on Linux CI')
 def test_lock_state_survives_fresh_python_module_instances(self):
  with tempfile.TemporaryDirectory() as directory,patch.dict(os.environ,{'DISDEX_ASTER_NONCE_STATE_DIR':directory},clear=True):
   first=nonce.next_signer_nonce('0x'+'33'*20,now_ms=1800000000000)
   nonce._LOCAL.clear()
   second=nonce.next_signer_nonce('0x'+'33'*20,now_ms=1800000000000)
   self.assertGreater(second,first)

if __name__=='__main__':unittest.main()
