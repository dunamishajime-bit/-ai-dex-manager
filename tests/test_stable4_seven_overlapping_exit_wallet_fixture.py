"""One overlapping seven-runner modeled-exit accounting regression.
The entries and marks are explicit fixtures, not strategy-generated orders.
"""
import json
import subprocess
import unittest
from pathlib import Path
from decimal import Decimal as D, ROUND_DOWN, localcontext
from scripts.research.stable4_offline_modeled_wallet_accounting import replay,RUNNERS
from tests import test_stable4_v52_current_native_offline_fixture as v52

ROOT=Path(__file__).resolve().parents[1]
M=300000
H=3600000

def read_fixture(name):
    return json.loads(subprocess.check_output(["node","--import","tsx","tests/"+name],cwd=ROOT))

class SevenOverlappingWalletFixture(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        a=read_fixture("stable4-three-modeled-exit-wallet-fixture.ts")
        b=read_fixture("stable4-remaining-exit-wallet-fixture.ts")
        assert not a["fullNativeBt"] and not b["fullNativeBt"]
        assert not a["orderAuthority"] and not b["orderAuthority"]
        t=b["t"]; assert a["frames"][0]["atMs"]==t
        v=v52.V52Fixtures(methodName="test_actual_v50_exit_intents_only");v.setUp()
        v.pos={"V50_POST_OPEN_BASIS":{"symbol":"NVDA","entryBasisBps":100,"nextCheckpointAt":v52.NOW,"checksCompleted":0,"maximumExitAt":v52.NOW+H}}
        v.ns["manage_positions"](v.s,{"NVDA":v.row(mid=100.1)})
        assert v.closed==[("V50_POST_OPEN_BASIS","BASIS_CONVERGED")]
        first=a["frames"]
        # Translate the second controlled fixture by one M5 interval, so its opens
        # overlap the first group's remaining FET and follow the R21/HYPE exits.
        second=b["exitObservations"]
        second.append({"id":"s","runner":"V52","symbol":"NVDA","atMs":t+H,"price":"100.1","reason":"BASIS_CONVERGED"})
        # Gross requests are fixture values, not assertions of adopted strategy sizing.
        gross={"p":".75","q":".5","i":".25","s":"1"}
        incoming=[{"id":e["id"],"runner":e["runner"],"symbol":e["symbol"],"side":"SHORT","gross":gross[e["id"]],"price":"101" if e["id"]=="s" else "100"} for e in second]
        e2={e["id"]:{k:e[k] for k in ("id","runner","symbol","price")}|{"funding":"0"} for e in second}
        def frame(at,opens,exits,marks):
            return {"atMs":at,"kind":"SYNTHETIC_MODELED_FRAME","opens":opens,"exits":exits,"marks":marks,"funding":dict.fromkeys(marks,"0")}
        times={e["id"]:e["atMs"]+M for e in second}
        assert times=={"p":t+3*H+2*M,"q":t+4*M,"i":t+3*M,"s":t+H+M}
        cls.frames=[first[0],
            frame(t+M,incoming,first[1]["exits"],{"f":"106","p":"100","q":"100","i":"100","s":"101"}),
            frame(t+2*M,[],first[2]["exits"],{"p":"100","q":"98","i":"96","s":"101"}),
            frame(times["i"],[],[e2["i"]],{"p":"100","q":"97","s":"101"}),
            frame(times["q"],[],[e2["q"]],{"p":"100","s":"101"}),
            frame(times["s"],[],[e2["s"]],{"p":"100"}),
            frame(times["p"],[],[e2["p"]],{})]
    def test_all_seven_overlapping_in_four_scenarios(self):
        for bps in (10,30):
            for sizing in ("FIXED_INITIAL","CURRENT_EQUITY"):
                with self.subTest(bps=bps,sizing=sizing),localcontext() as ctx:
                    ctx.prec=70
                    f=D(bps)/D(20000)
                    # Independently reconstruct initial fees, closed R21/HYPE PnL,
                    # FET marked PnL, and exit fees before the second batch.
                    pre=D(10000)-D(15000)*f-D(240)-D(250)+D(420)-D(7990)*f
                    basis=D(10000) if sizing=="FIXED_INITIAL" else pre
                    q={k:(basis*D(g)/D(px)).quantize(D(".000000000001"),rounding=ROUND_DOWN)
                       for k,g,px in (("p",".75","100"),("q",".5","100"),("i",".25","100"),("s","1","101"))}
                    # Separate closed-form settlement, without the replay loop.
                    expected=D(10000)-D(240)+D(210)-D(250)-D(15000+3240+7210+4750)*f
                    for k,entry,exit in (("p","100","102.5"),("q","100","99.2"),("i","100","98"),("s","101","100.1")):
                        expected+=q[k]*(D(entry)-D(exit)-(D(entry)+D(exit))*f)
                    out=replay(self.frames,fee_bps=bps,sizing=sizing,audit_gross=True)
                    self.assertEqual(D(out["frames"][1]["preEntryEquity"]),pre)
                    self.assertEqual({x["id"]:D(x["qty"]) for x in out["frames"][1]["opened"]},q)
                    self.assertEqual(D(out["terminal"]),expected)
                    self.assertEqual(out["closedByRunner"],dict.fromkeys(RUNNERS,1))
                    self.assertEqual(sum(out["winsByRunner"].values()),4)
                    self.assertEqual(D(out["frames"][-1]["totalGross"]),0)
                    self.assertTrue(all(not x["aboveGrossCap"] for x in out["frames"]))
                    self.assertEqual(sum(D(x) for x in out["frames"][-1]["runnerMtm"].values()),expected-D(10000))
                    self.assertFalse(out["fullNativeBt"]);self.assertFalse(out["signedMtm"]);self.assertFalse(out["orderAuthority"])
                    print("FIXTURE",bps,sizing,"SETTLEMENT_MATCH","ALL_SEVEN_CLOSED")
