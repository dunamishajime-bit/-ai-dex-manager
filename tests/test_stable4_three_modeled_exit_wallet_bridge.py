import json
import subprocess
import unittest
from pathlib import Path
from decimal import Decimal as D
from scripts.research.stable4_offline_modeled_wallet_accounting import replay

ROOT=Path(__file__).resolve().parents[1]

class ThreeModeledExitWalletBridgeTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        raw=subprocess.check_output(["node","--import","tsx","tests/stable4-three-modeled-exit-wallet-fixture.ts"],cwd=ROOT)
        cls.data=json.loads(raw)
    def test_actual_exit_models_into_same_wallet(self):
        self.assertFalse(self.data["fullNativeBt"])
        self.assertFalse(self.data["orderAuthority"])
        for bps,expected in [(10,"9704.900"),(30,"9674.700")]:
            for sizing in ("FIXED_INITIAL","CURRENT_EQUITY"):
                result=replay(self.data["frames"],fee_bps=bps,sizing=sizing,audit_gross=True)
                self.assertEqual(D(result["terminal"]),D(expected))
                self.assertEqual(sum(result["closedByRunner"].values()),3)
                self.assertEqual(sum(result["winsByRunner"].values()),1)
                self.assertEqual(result["winsByRunner"]["FET"],1)
                self.assertEqual(result["frames"][1]["opened"],[])
                self.assertEqual(D(result["frames"][-1]["totalGross"]),0)
                self.assertEqual(D(result["terminal"])-D(10000),sum(D(v) for v in result["frames"][-1]["runnerMtm"].values()))
                self.assertFalse(result["signedMtm"])
                self.assertFalse(result["orderAuthority"])
                self.assertFalse(result["fullNativeBt"])
