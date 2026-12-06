import importlib.util
import json
from pathlib import Path,PurePosixPath
import sys
import tempfile
import unittest
from unittest.mock import patch
ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT/'scripts/ops/deploy'))
spec=importlib.util.spec_from_file_location('root_dd_readiness',ROOT/'scripts/ops/deploy/disdex_runner_scoped_order_enable.py')
mod=importlib.util.module_from_spec(spec);spec.loader.exec_module(mod)
class RootDdReadinessTests(unittest.TestCase):
 def test_missing_live_guard_cannot_be_treated_as_a_ready_runtime(self):
  with tempfile.TemporaryDirectory() as name:
   base=Path(name);release=base/('a'*40);(release/'docs/production').mkdir(parents=True)
   (release/'docs/production/STABLE4_DD30_INTEGRATED_SOURCE_MANIFEST_20261123.json').write_text('{}')
   with patch.object(mod,'RELEASE_ROOT',base):
    with self.assertRaisesRegex(ValueError,'LIVE_DD_ORDER_PATH_MISSING'):mod._validate_live_dd_observer('a'*40)
 def test_every_live_launch_pins_the_correct_dd_role_and_shared_ledger(self):
  names={'V12_V4':'V4','PENGU_V8':'PENGU','QUALITY102_CAUSAL_V1':'Q102','V52':'V52','FET_BRK48_RESIDUAL':'FET','IDLE_PRIORITY_SHORT':'IDLE'}
  for runner,role in names.items():
   with patch.object(mod,'RELEASE_ROOT',PurePosixPath('/home/deploy/disdex-trading/releases')):
    env,command=mod._live_runtime_contract(runner=runner,source_sha='a'*40,unit=mod.RUNNER_SPECS[runner]['unit_template'].format(sha='a'*40))
   self.assertIn('Environment=DISDEX_STABLE4_DD_PREORDER_REQUIRED=true',env)
   self.assertIn('Environment=DISDEX_STABLE4_DD_RUNNER='+role,env)
   self.assertIn('DISDEX_STABLE4_DD_STATE_PATH=/var/lib/disdex/shared/stable4-live/dd-ledger.json',command)
if __name__=='__main__':unittest.main()
