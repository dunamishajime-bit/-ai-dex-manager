import unittest,json,hashlib
from pathlib import Path
from scripts.research.stable4_gpt03_common_integration_handoff import entry_index,readgz,REGIMES,START,END,H,M
ROOT=Path(__file__).resolve().parents[1]/"docs/research/gpt03-data-infrastructure"
OUT=ROOT/"common-synthetic-handoff"
def digest(p,text=False):
    b=p.read_bytes()
    if text:b=b.replace(b"\r\n",b"\n")
    return hashlib.sha256(b).hexdigest()
class CommonHandoff(unittest.TestCase):
    def test_complete_package_and_candidate_reference(self):
        d=json.loads((OUT/"handoff-manifest.json").read_bytes())
        self.assertEqual(d["periodUtc"],[START,END])
        self.assertEqual([c["regime"] for c in d["cases"]],list(REGIMES))
        self.assertEqual(d["seed"],202611272401)
        self.assertFalse(d["orderAuthority"]);self.assertFalse(d["sharedWalletComplete"])
        self.assertEqual(d["verifiedOriginalEvidenceFiles"],138)
        allrows=[]
        for c in d["cases"]:
            reg=c["regime"];sub=OUT/reg
            for f in c["files"]:
                p=OUT/f["path"]
                self.assertEqual(digest(p),f["sha256"]);self.assertEqual(p.stat().st_size,f["bytes"])
            for receipt in c["auditReceipts"].values():
                self.assertEqual(digest(ROOT/receipt["path"],True),receipt["sha256"])
            p=readgz(sub/"PENGU-candidates-and-decisions.json.gz")
            q=readgz(sub/"Q102-monthly-decisions-and-exits.json.gz")
            self.assertEqual(len(p["decisions"]),8760)
            self.assertEqual([r["decisionTs"] for r in p["decisions"]],list(range(START+M,END+M,H)))
            self.assertEqual(len(q["months"]),12)
            rows=[r for x in q["months"] for r in x["records"]]
            self.assertEqual([r["decisionTs"] for r in rows],list(range(START,END,H)))
            index=entry_index(p,rows,reg);allrows.extend(index)
            a=[r for r in index if r["runner"]=="PENGU"];b=[r for r in index if r["runner"]=="Q102"]
            self.assertEqual(c["candidateCounts"],{"PENGU":len(a),"Q102":len(b)})
            both=sorted({r["earliestEntryTs"] for r in a}&{r["earliestEntryTs"] for r in b})
            self.assertEqual(c["sameEarliestEntryTs"],both)
            self.assertEqual(c["sameEarliestEntryClocks"],len(both))
        p=OUT/d["candidateIndex"]["path"]
        self.assertEqual(digest(p),d["candidateIndex"]["sha256"])
        self.assertEqual(readgz(p)["rows"],allrows)
        self.assertEqual(len(allrows),d["candidateCount"])
        self.assertEqual(len(allrows),6238)
