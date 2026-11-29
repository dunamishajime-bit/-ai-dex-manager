import json,unittest,datetime
from pathlib import Path
from scripts.research.stable4_gpt03_v52_yahoo_annual_proxy import sessions,reference_events,M,H
ROOT=Path(__file__).resolve().parents[1]/"docs/research/gpt03-data-infrastructure"
class YahooAnnualProxy(unittest.TestCase):
    def test_reference_events_causal_and_early_close(self):
        c=sessions();a,b=c["2025-11-28"]
        rows=[[a,100,120,90,110,1],[a+H,110,130,100,125,2],[b,125,145,110,135,0]]
        self.assertEqual(reference_events(rows,c),[(a+M,100,"SESSION_OPEN_DELAYED_5M"),(a+H,110,"CONFIRMED_H1_CLOSE"),(a+2*H,125,"CONFIRMED_H1_CLOSE"),(b,135,"PROVIDER_EARLY_CLOSE_RECORD")])
    def test_sealed_diagnostics(self):
        a=json.loads((ROOT/"v52-yahoo-annual-proxy-audit.json").read_bytes())
        b=json.loads((ROOT/"v52-yahoo-annual-prior-volume-diagnostic.json").read_bytes())
        self.assertEqual(a["periodUtc"],b["periodUtc"])
        self.assertEqual(a["asterInputPins"],b["asterInputPins"])
        self.assertEqual(a["referenceAudit"],b["referenceAudit"])
        self.assertTrue(b["priorVolumeDiagnostic"])
        for x in (a,b):
            self.assertFalse(x["fullNativeV52AnnualReplay"]);self.assertFalse(x["actualVenueFillCertified"])
            self.assertEqual(len(x["results"]),4)
            self.assertTrue(all(y["audit"]["cashReconciled"] for y in x["results"]))
            self.assertEqual(sum(r["newBars"] for r in x["referenceAudit"]),45)
        self.assertTrue(all(x["closed"]==71 for x in a["results"]))
        self.assertTrue(all(x["closed"]==6 and x["audit"]["zeroVolumeDiagnostics"]["entryPriorM5ZeroVolume"]==0 for x in b["results"]))
