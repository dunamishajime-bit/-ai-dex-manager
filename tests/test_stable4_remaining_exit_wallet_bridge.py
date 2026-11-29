import json
import subprocess
import unittest
from pathlib import Path
from decimal import Decimal as D
from scripts.research.stable4_offline_modeled_wallet_accounting import replay
from tests import test_stable4_v52_current_native_offline_fixture as v52

ROOT=Path(__file__).resolve().parents[1]
class RemainingExitHelpersWalletBridge(unittest.TestCase):
    def test_four_selected_exit_helpers_one_account(self):
        raw=subprocess.check_output(["node","--import","tsx","tests/stable4-remaining-exit-wallet-fixture.ts"],cwd=ROOT)
        data=json.loads(raw)
        self.assertFalse(data["fullNativeBt"]);self.assertFalse(data["orderAuthority"])
        t=data["t"];m=300000
        # Existing V52 fixture extracts exact selected source methods without constructing any client.
        v=v52.V52Fixtures(methodName="test_actual_v50_exit_intents_only");v.setUp()
        v.pos={"V50_POST_OPEN_BASIS":{"symbol":"NVDA","entryBasisBps":100,"nextCheckpointAt":v52.NOW,"checksCompleted":0,"maximumExitAt":v52.NOW+3600000}}
        v.ns["manage_positions"](v.s,{"NVDA":v.row(mid=100.1)})
        self.assertEqual(v.closed,[("V50_POST_OPEN_BASIS","BASIS_CONVERGED")])
        # The decision is genuine source-helper output; the price and clock mapping are explicit
        # synthetic assumptions, not a venue execution or a source-native annual tape.
        exits=data["exitObservations"]+[{"id":"s","runner":"V52","symbol":"NVDA","atMs":t+3600000,"price":"100.1","reason":"BASIS_CONVERGED"}]
        opens=[{"id":e["id"],"runner":e["runner"],"symbol":e["symbol"],"side":"SHORT","qty":"1","price":"101" if e["id"]=="s" else "100"} for e in exits]
        def frame(at,opens,exits,marks):
            return {"atMs":at,"kind":"SYNTHETIC_MODELED_FRAME","opens":opens,"exits":exits,"marks":marks,"funding":dict.fromkeys(marks,"0")}
        marks={o["id"]:o["price"] for o in opens}
        frames=[frame(t,opens,[],marks.copy())]
        for e in sorted(exits,key=lambda e:e["atMs"]):
            marks.pop(e["id"])
            # Unchanged marks for other sleeves are controlled fixture inputs only.
            frames.append(frame(e["atMs"],[],[{k:e[k] for k in ("id","runner","symbol","price")}|{"funding":"0"}],marks.copy()))
        for fee,expected in ((10,"10000.7996"),(30,"9999.9988")):
            out=replay(frames,fee_bps=fee,audit_gross=True)
            self.assertEqual(D(out["terminal"]),D(expected))
            self.assertEqual(sum(out["closedByRunner"].values()),4)
            self.assertEqual(sum(out["winsByRunner"].values()),3)
            self.assertFalse(out["fullNativeBt"]);self.assertFalse(out["signedMtm"]);self.assertFalse(out["orderAuthority"])
            self.assertEqual(D(out["terminal"])-D(10000),sum(D(x) for x in out["frames"][-1]["runnerMtm"].values()))
