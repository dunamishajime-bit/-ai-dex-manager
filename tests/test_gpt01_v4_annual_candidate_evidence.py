"""Check all-month V4 candidate observation lineage. No execution claims."""
import collections,gzip,hashlib,json,subprocess,unittest
from pathlib import Path
P=Path(__file__).resolve().parents[1]/"docs/research/stable4-dd30-gpt01/v4-entry"
ROOT=P.parents[3]
def load(p):
    with gzip.open(p,"rt",encoding="utf-8") as f:return json.load(f)
class V4AnnualCandidateEvidence(unittest.TestCase):
    def test_candidate_observations_and_source_pins(self):
        m=json.loads((P/"T03-entry-manifest.json").read_bytes())
        s=json.loads((P/"T03-entry-summary.json").read_bytes())
        self.assertEqual(m["sourceCommit"],"41a7674285f6db85714d7030beac9c7c458655ff")
        for path,sha in m["sourcePins"].items():
            raw=subprocess.check_output(["git","show",m["sourceCommit"]+":"+path],cwd=ROOT)
            self.assertEqual(hashlib.sha256(raw).hexdigest(),sha)
            self.assertEqual((ROOT/path).read_bytes().replace(b"\r\n",b"\n"),raw.replace(b"\r\n",b"\n"))
        for d in (m,s):
            for k in ("orderAuthority","venueFillCertified","fullNativeBt"):self.assertIs(d[k],False)
        self.assertEqual(len(m["catalog"]),41)
        self.assertEqual(sum(map(len,m["rejected"].values())),1)
        counts=collections.Counter(); unique={}; observed=0; previous=1759276800000
        for row in s["months"]:
            p=P/row["file"];self.assertEqual(hashlib.sha256(p.read_bytes()).hexdigest(),row["sha256"])
            d=load(p);self.assertFalse(d["orderAuthority"])
            for x in d["records"]:
                self.assertEqual(x["t"],previous);previous+=3600000
                counts[x["status"]]+=1
                for c in x.get("candidates",[]) if x["status"]=="OBSERVED" else []:
                    self.assertFalse(c["orderEnabled"]); self.assertTrue(c["shadow"])
                    self.assertFalse(c["route"]=="REC_Y06_REV_D0_T72" and c["effectiveSide"]=="SHORT")
                    self.assertLessEqual(c["eligibleEntryTs"],x["t"])
                    key="|".join(map(str,[c["symbol"],c["route"],c["effectiveSide"],c["eligibleEntryTs"]]))
                    unique.setdefault(key,(x["t"],c));observed+=1
        self.assertEqual(previous,1790812800000)
        self.assertEqual(counts,{"OBSERVED":8645,"BLOCKED_H1_GAP":81,"BLOCKED_NATIVE_ERROR":34})
        self.assertEqual((len(unique),observed),(1464,2537))
        a=load(P/"T03-unique-candidates.json.gz");self.assertFalse(a["venueFillCertified"])
        self.assertEqual(len(a["candidates"]),len(unique))
        for c in a["candidates"]:
            t,raw=unique[c["key"]]
            self.assertEqual((c["firstObservedTs"],c["candidate"]),(t,raw))
            self.assertEqual(c["firstObservedAtEligibleClock"],t==c["entryEligibleTs"])
            self.assertEqual(c["status"],"ENTRY_CANDIDATE_NOT_ADMISSION_NOT_FILL")
        self.assertEqual(s["firstSeenLateCandidates"],sum(t!=c["eligibleEntryTs"] for t,c in unique.values()))
if __name__=="__main__":unittest.main()
