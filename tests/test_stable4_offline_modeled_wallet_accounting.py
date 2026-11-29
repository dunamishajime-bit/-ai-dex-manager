import unittest
from decimal import Decimal as D
from scripts.research.stable4_offline_modeled_wallet_accounting import replay,RUNNERS

def fixture():
    opens=[{"id":k,"runner":k,"symbol":k+"-fixture","side":"LONG" if i%2==0 else "SHORT","qty":"1","price":"100"} for i,k in enumerate(RUNNERS)]
    def frame(t,opens,exits,marks,funding):
        return {"atMs":t,"kind":"SYNTHETIC_MODELED_FRAME","opens":opens,"exits":exits,"marks":marks,"funding":funding}
    marks={k:"90" for k in RUNNERS}; zero={k:"0" for k in RUNNERS}
    exits=[{"id":k,"runner":k,"symbol":k+"-fixture","price":"90"} for k in RUNNERS]
    return [frame(1000,opens,[],{k:"100" for k in RUNNERS},zero),frame(2000,[],[],marks,{**zero,"PENGU":"-1"}),frame(3000,[],exits,{}, {})]

class ModeledWalletTest(unittest.TestCase):
    def test_all_seven_same_account_fees_and_funding(self):
        for bps,expected in [(10,"9988.335"),(30,"9987.005")]:
            r=replay(fixture(),fee_bps=bps)
            self.assertEqual(D(r["terminal"]),D(expected))
            self.assertEqual(r["closedByRunner"],dict.fromkeys(RUNNERS,1))
            self.assertEqual(sum(r["winsByRunner"].values()),3)
            self.assertFalse(r["fullNativeBt"]);self.assertFalse(r["signedMtm"]);self.assertFalse(r["orderAuthority"])
            self.assertEqual(D(r["frames"][-1]["equity"])-D(10000),sum(D(v) for v in r["frames"][-1]["runnerMtm"].values()))
            self.assertGreater(D(r["frames"][1]["portfolioMaxDd"]),0)
    def test_missing_mark_or_funding_refused(self):
        for field in ("marks","funding"):
            f=fixture();f[1][field].pop("Q102")
            with self.assertRaisesRegex(ValueError,"COVERAGE"):replay(f)
    def test_owner_mismatch_and_reused_id_refused(self):
        f=fixture();f[2]["exits"][0]["runner"]="Q102"
        with self.assertRaisesRegex(ValueError,"OWNER_MISMATCH"):replay(f)
        f=fixture();f[1]["opens"].append(f[0]["opens"][0])
        with self.assertRaisesRegex(ValueError,"OPEN_IDENTITY"):replay(f)
    def test_unclosed_and_clock_refused(self):
        with self.assertRaisesRegex(ValueError,"TERMINAL_OPEN"):replay(fixture()[:2])
        f=fixture();f[2]["atMs"]=f[1]["atMs"]
        with self.assertRaisesRegex(ValueError,"FRAME_CLOCK"):replay(f)
    def test_marking_uses_one_equity_denominator(self):
        r=replay(fixture(),fee_bps=10)
        f=r["frames"][1]
        self.assertLess(abs(D(f["cryptoGross"])+D(f["stockGross"])-D(f["totalGross"])),D("1e-25"))
        self.assertFalse(f["aboveGrossCap"])
