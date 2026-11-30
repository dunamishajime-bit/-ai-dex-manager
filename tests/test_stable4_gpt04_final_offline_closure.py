import ast,hashlib,json,pathlib,unittest
ROOT=pathlib.Path(__file__).resolve().parents[1];D=ROOT/"docs/research"
class FinalOfflineClosure(unittest.TestCase):
    def test_closure(self):
        r=json.loads((D/"STABLE4_GPT04_FINAL_OFFLINE_CLOSURE_20261130.json").read_bytes())
        self.assertEqual(r["status"],"OFFLINE_RESEARCH_DELIVERABLES_COMPLETE_NATIVE_CERTIFICATION_BLOCKED")
        for k in ("orderAuthority","productionChanged","releaseRecommended","nativeAnnualCertified","nativeSyntheticCertified","officialMtmCertified","strictAnnualReturnAvailable","sensitivityAdopted"):self.assertFalse(r[k])
        for n,h in r["evidencePins"].items():
            if n.startswith("STABLE4_"):self.assertEqual(hashlib.sha256((D/n).read_bytes()).hexdigest(),h)
        self.assertEqual(r["latestSecondaryM5Parity"]["HYPE"]["matchedEntryExitPriceTime"],27)
        self.assertEqual(r["latestSecondaryM5Parity"]["IDLE"]["matchedEntryExitPriceTime"],174)
        self.assertEqual(r["latestSecondaryM5Parity"]["HYPE"]["reasonLabelDifferences"],2)
        h=r["headroom"];self.assertEqual(h["mtmRows"],420484);self.assertEqual(h["uniqueDriftClockCount"],59);self.assertEqual(h["totalDriftRows"],236)
        self.assertTrue(h["noNewEntriesAtBreachClocks"])
        for a in h["arms"].values():
            self.assertEqual(len(a["grossEpisodes"]),5);self.assertEqual(a["entriesAtDriftClocks"],0)
            self.assertEqual(a["q102EntriesAfterObservedDD30"],0);self.assertGreater(a["eventQ102MaxDd"],.30)
            self.assertGreater(a["accountMaxDd"],.30)
            self.assertLess(abs(a["eventQ102MaxDd"]-a["sampledQ102MaxDd"]),.001)
        self.assertEqual({x["id"] for x in r["blockers"]},{"Q102_STRICT_EXIT","H48_SIZING","V52_L2","OFFICIAL_MTM","RISK_OUTCOME"})
        self.assertEqual(r["q102PublicFunding"]["rawRows"],51551);self.assertEqual(r["q102PublicFunding"]["modeledEvents"],1009)
        self.assertFalse(r["q102PublicFunding"]["officialAccountCertified"])
    def test_source(self):
        ast.parse((ROOT/"scripts/research/stable4_gpt04_final_offline_closure.py").read_text(encoding="utf8"))
if __name__=="__main__":unittest.main()
