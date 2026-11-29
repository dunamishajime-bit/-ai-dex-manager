"""Offline regression of the immutable T16 handoff checkpoint."""
import gzip,hashlib,json,pathlib,unittest,collections,ast
ROOT=pathlib.Path(__file__).resolve().parents[1]
DOC=ROOT/"docs/research"
def sha(b):return hashlib.sha256(b).hexdigest()
class T16AnnualHandoff(unittest.TestCase):
    def test_candidate_union(self):
        r=json.loads((DOC/"STABLE4_T16_ANNUAL_HANDOFF_20261129.json").read_bytes())
        b=(DOC/"STABLE4_T16_ANNUAL_CANDIDATE_UNION_20261129.jsonl.gz").read_bytes()
        raw=gzip.decompress(b);x=[json.loads(l) for l in raw.splitlines()]
        self.assertEqual(sha(b),r["candidateTape"]["sha256"]);self.assertEqual(sha(raw),r["candidateTape"]["decodedSha256"])
        self.assertEqual(len(b),r["candidateTape"]["bytes"])
        self.assertEqual(len(x),r["candidateRows"]);self.assertEqual(len(x),2351)
        self.assertEqual(len({(c["runner"],c["symbol"],c["route"],c["side"],c["entryTs"]) for c in x}),len(x))
        self.assertEqual(dict(collections.Counter(c["runner"]+"/"+c["status"] for c in x)),r["candidateStatusCounts"])
        self.assertTrue(all(c["orderAuthority"] is False and 1759276800000<=c["entryTs"]<1790812800000 for c in x))
        self.assertEqual(sum(c["route"].startswith("R21_") for c in x),390)
        self.assertTrue(all(c["requestedGross"] is None for c in x if c["runner"]=="HYPE"))
        clocks=collections.Counter(c["entryTs"] for c in x)
        self.assertEqual(sum(v>1 for v in clocks.values()),518)
    def test_scope_and_blockers(self):
        r=json.loads((DOC/"STABLE4_T16_ANNUAL_HANDOFF_20261129.json").read_bytes())
        self.assertTrue(r["annualPeriodAligned"]);self.assertFalse(r["syntheticAligned"])
        self.assertFalse(r["currentNativeBtComplete"]);self.assertFalse(r["officialFillsCertified"]);self.assertFalse(r["orderAuthority"])
        self.assertEqual(r["annualWindow"],[1759276800000,1790812800000])
        self.assertEqual(r["baselineChanges"],0);self.assertEqual(r["crossPeerFileConflicts"],0)
        self.assertEqual(r["v52CoverageRows"],525600)
        self.assertEqual(r["missingRunners"],["PENGU","Q102"])
        ast.parse((ROOT/"scripts/research/stable4_t16_annual_handoff_audit.py").read_text(encoding="utf-8-sig"))
if __name__=="__main__":unittest.main()
