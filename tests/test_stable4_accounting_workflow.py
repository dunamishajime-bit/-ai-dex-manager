from pathlib import Path
import unittest
class AccountingWorkflowTests(unittest.TestCase):
 def test_short_lived_claim_happens_only_after_source_and_plan_staging(self):
  value=(Path(__file__).resolve().parents[1]/'.github/workflows/disdex-stable4-dd30-monitor-cutover.yml').read_text(encoding='utf8')
  self.assertLess(value.index('name: Stage exact helper'),value.index('name: Claim exact candidate'))
  self.assertLess(value.index('name: Claim exact candidate'),value.index('name: Run formal monitor-only'))
  self.assertIn('args=(--prepare-live-accounting)',value)
  staged=value.split('name: Stage exact helper',1)[1].split('name: Claim exact candidate',1)[0]
  helper_block=staged.split('helper="$RUNNER_TEMP/stable4-dd30-candidate/disdex_stable4_live_dd_prepare.py"',1)[1].split('\n          fi',1)[0]
  self.assertIn('git show "$GITHUB_SHA:scripts/ops/deploy/disdex_stable4_live_dd_prepare.py"',helper_block)
  self.assertIn('"$helper" "root@$HOST:$remote/"',helper_block)
  self.assertNotIn('candidate-src',helper_block)
  self.assertIn('scripts/ops/deploy/disdex_stable4_dd_trade_window_repair.py',staged)
  self.assertIn("'orders_enabled':False",value)
  self.assertIn("'final':False",value)
  self.assertIn('environment:\n      name: disdex-production',value)
if __name__=='__main__':unittest.main()
