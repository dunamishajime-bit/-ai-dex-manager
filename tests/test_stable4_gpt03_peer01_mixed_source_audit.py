import json,unittest
from pathlib import Path
from scripts.research.stable4_gpt03_peer01_mixed_source_audit import choose,H
D=Path(__file__).resolve().parents[1]/"docs/research/gpt03-data-infrastructure"
class IndependentMixedSourceAudit(unittest.TestCase):
    def test_aster_zero_volume_is_not_gap(self):
        a=[0,2,3,1,2,0,H-1,0,0,0,0]
        b=[0,4,5,3,4,100,H-1,400,1,50,200]
        self.assertEqual(choose(a,b,0,H),(a,"ASTER"))
        self.assertEqual(choose(None,b,0,H),(b,"BINANCE"))
        a[6]=H
        self.assertEqual(choose(a,b,0,H),(b,"BINANCE"))
        with self.assertRaises(ValueError):choose(a,None,0,H)
    def test_sealed_peer_provenance(self):
        d=json.loads((D/"peer01-mixed-source-independent-audit.json").read_bytes())
        self.assertEqual(d["seriesVerified"],40)
        self.assertEqual(d["rowsVerified"],2385600)
        self.assertEqual(d["februaryPublisherRowsVerified"],4752)
        self.assertEqual(d["annualCounts"]["1h"],{"ASTER":167120,"BINANCE":8080,"MISSING":0})
        self.assertEqual(d["annualCounts"]["5m"],{"ASTER":2005446,"BINANCE":96954,"MISSING":0})
        self.assertEqual(d["warmupH1Counts"],{"ASTER":84034,"BINANCE":23966,"MISSING":0})
        self.assertEqual(d["trainingClocksWithAnyBinanceRow"]+d["trainingClocksPureAster"],8760)
        self.assertFalse(d["orderAuthority"])
        self.assertFalse(d["actualVenueFillCertified"])
