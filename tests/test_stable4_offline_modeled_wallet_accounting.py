import unittest
from decimal import Decimal as D
from scripts.research.stable4_offline_modeled_wallet_accounting import replay,RUNNERS

def fixture():
    opens=[{"id":k,"runner":k,"symbol":k+"-fixture","side":"LONG" if i%2==0 else "SHORT","qty":"1","price":"100"} for i,k in enumerate(RUNNERS)]
    def frame(t,opens,exits,marks,funding):
        return {"atMs":t,"kind":"SYNTHETIC_MODELED_FRAME","opens":opens,"exits":exits,"marks":marks,"funding":funding}
    marks={k:"90" for k in RUNNERS}; zero={k:"0" for k in RUNNERS}
    exits=[{"id":k,"runner":k,"symbol":k+"-fixture","price":"90","funding":"0"} for k in RUNNERS]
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

    def test_exit_timestamp_funding_is_attributed_once(self):
        for bps in (10,30):
            base=replay(fixture(),fee_bps=bps)
            f=fixture();f[2]["exits"][2]["funding"]="-2.125"
            out=replay(f,fee_bps=bps)
            self.assertEqual(D(out["terminal"]),D(base["terminal"])-D("2.125"))
            self.assertEqual(D(out["totalFunding"]),D("-3.125"))
            self.assertEqual(D(out["frames"][-1]["runnerMtm"]["PENGU"]),D(base["frames"][-1]["runnerMtm"]["PENGU"])-D("2.125"))
        f=fixture();del f[2]["exits"][0]["funding"]
        with self.assertRaisesRegex(ValueError,"EXIT_FUNDING_COVERAGE"):replay(f)
    def test_four_size_fee_scenarios_use_same_batch_preentry_equity(self):
        def frame(t,opens,exits,marks,funding):
            return {"atMs":t,"kind":"SYNTHETIC_MODELED_FRAME","opens":opens,"exits":exits,"marks":marks,"funding":funding}
        def op(i,k,g):return {"id":i,"runner":k,"symbol":k+"-fixture","side":"LONG","gross":g,"price":"100"}
        def ex(i,k,p):return {"id":i,"runner":k,"symbol":k+"-fixture","price":p,"funding":"0"}
        f=[frame(1000,[op("a","V4","1")],[],{"a":"100"},{"a":"0"}),
           frame(2000,[op("b","Q102","0.5"),op("c","PENGU","0.5")],[ex("a","V4","110")],{"b":"100","c":"100"},{"b":"0","c":"0"}),
           frame(3000,[],[ex("b","Q102","110"),ex("c","PENGU","110")],{}, {})]
        for bps in (10,30):
            fixed=replay(f,fee_bps=bps,sizing="FIXED_INITIAL")
            compound=replay(f,fee_bps=bps,sizing="CURRENT_EQUITY")
            self.assertEqual(D(fixed["frames"][1]["opened"][0]["qty"]),D(50))
            b=compound["frames"][1]
            self.assertEqual(D(b["opened"][0]["qty"]),D(b["opened"][1]["qty"]))
            self.assertGreater(D(b["opened"][0]["qty"]),D(50))
            self.assertEqual(D(b["sizingBasis"]),D(b["preEntryEquity"]))
            self.assertGreater(D(compound["terminal"]),D(fixed["terminal"]))
            self.assertFalse(compound["fullNativeBt"])
    def test_surviving_marks_and_funding_precede_sizing(self):
        f=fixture()
        # Test a supplied extra synthetic modeled open, not a signal.
        for e in f[0]["opens"]:e["gross"]="0.01";del e["qty"]
        f[1]["opens"]=[{"id":"new","runner":"V4","symbol":"additional-fixture","side":"LONG","gross":"0.1","price":"100"}]
        f[1]["marks"]["new"]="100";f[1]["funding"]["new"]="0"
        f[2]["exits"].append({"id":"new","runner":"V4","symbol":"additional-fixture","price":"100","funding":"0"})
        out=replay(f,fee_bps=10,sizing="CURRENT_EQUITY")
        self.assertEqual(D(out["frames"][1]["preEntryEquity"]),D("9988.65"))
        self.assertEqual(D(out["frames"][1]["opened"][0]["qty"]),D("9.98865"))

    def test_gross_audit_checks_simultaneous_batch_and_fees(self):
        def frame(t,opens,exits,marks,funding):
            return {"atMs":t,"kind":"SYNTHETIC_MODELED_FRAME","opens":opens,"exits":exits,"marks":marks,"funding":funding}
        def tape(crypto,stock):
            ops=[{"id":"c","runner":"V4","symbol":"BTCUSDT","side":"LONG","qty":str(crypto),"price":"100"},
                 {"id":"s","runner":"V52","symbol":"NVDA","side":"LONG","qty":str(stock),"price":"100"}]
            exits=[{k:e[k] for k in ("id","runner","symbol","price")} | {"funding":"0"} for e in ops]
            return [frame(1000,ops,[],{"c":"100","s":"100"},{"c":"0","s":"0"}),frame(2000,[],exits,{}, {})]
        for bps in (10,30):
            self.assertTrue(replay(tape(200,200),fee_bps=bps,audit_gross=True)["grossAdmissionAudit"])
            for c,s in [(300,10),(1,400),(250,175)]:
                with self.assertRaisesRegex(ValueError,"POST_ENTRY_GROSS_CAP_EXCEEDED"):
                    replay(tape(c,s),fee_bps=bps,audit_gross=True)
            self.assertTrue(replay(tape(250,175),fee_bps=bps)["frames"][0]["aboveGrossCap"])
    def test_mark_drift_does_not_invent_an_exit_or_admit_new_batch(self):
        e={"id":"a","runner":"V4","symbol":"BTCUSDT","side":"SHORT","qty":"290","price":"100"}
        f=[{"atMs":1000,"kind":"SYNTHETIC_MODELED_FRAME","opens":[e],"exits":[],"marks":{"a":"100"},"funding":{"a":"0"}},
           {"atMs":2000,"kind":"SYNTHETIC_MODELED_FRAME","opens":[],"exits":[],"marks":{"a":"102"},"funding":{"a":"0"}},
           {"atMs":3000,"kind":"SYNTHETIC_MODELED_FRAME","opens":[],"exits":[{"id":"a","runner":"V4","symbol":"BTCUSDT","price":"102","funding":"0"}],"marks":{},"funding":{}}]
        r=replay(f,fee_bps=30,audit_gross=True)
        self.assertTrue(r["frames"][1]["aboveGrossCap"])
        self.assertEqual(r["closedByRunner"]["V4"],1)
        self.assertEqual(r["frames"][1]["opened"],[])
        f[1]["opens"]=[{"id":"b","runner":"PENGU","symbol":"PENGUUSDT","side":"LONG","qty":"1","price":"100"}]
        f[1]["marks"]["b"]="100";f[1]["funding"]["b"]="0"
        with self.assertRaisesRegex(ValueError,"PRE_ENTRY_GROSS_CAP_EXCEEDED"):
            replay(f,fee_bps=30,audit_gross=True)
