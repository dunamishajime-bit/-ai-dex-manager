import collections,gzip,hashlib,json,pathlib,unittest
ROOT=pathlib.Path(__file__).resolve().parents[1];D=ROOT/"docs/research"
def sha(x):return hashlib.sha256(x).hexdigest()
class T16Refresh(unittest.TestCase):
 def test_union_and_parity(self):
  s=json.loads((D/"STABLE4_T16_ANNUAL_HANDOFF_V2_20261129.json").read_bytes());b=(D/"STABLE4_T16_ANNUAL_CANDIDATE_UNION_V2_20261129.jsonl.gz").read_bytes();raw=gzip.decompress(b);x=list(map(json.loads,raw.splitlines()))
  self.assertEqual(sha(b),s["candidateTape"]["sha256"]);self.assertEqual(sha(raw),s["candidateTape"]["decodedSha256"])
  self.assertEqual(len(x),2465);self.assertEqual(len({(r["runner"],r["symbol"],r["route"],r["side"],r["entryTs"]) for r in x}),2465)
  self.assertEqual(dict(collections.Counter(r["runner"]+"/"+r["status"] for r in x)),s["statusCounts"])
  self.assertEqual(s["r21ExitParity"],{"exactPriceClock":368,"differentPriceOrClock":22})
  self.assertEqual(s["r21TimeExitAdjudication"]["resolved"],22)
  for r in s["r21TimeExitAdjudication"]["rows"]:
   self.assertEqual(r["expiryM5Open"],r["r21Price"]);self.assertNotEqual(r["r21Price"],r["v4Price"])
  self.assertTrue(all(r["orderAuthority"] is False for r in x))
  self.assertEqual(sum(r["source"].get("r21ConflictAdjudication")=="PINNED_EXPIRY_M5_OPEN_MATCH" for r in x),22)
 def test_scope(self):
  s=json.loads((D/"STABLE4_T16_ANNUAL_HANDOFF_V2_20261129.json").read_bytes())
  self.assertTrue(s["annualPeriodAligned"]);self.assertTrue(s["syntheticDataAligned"]);self.assertFalse(s["syntheticReplayComplete"])
  self.assertFalse(s["currentNativeBtComplete"]);self.assertFalse(s["officialFillsCertified"]);self.assertFalse(s["orderAuthority"])
  self.assertEqual(s["alignedSynthetic"]["localJsonHashesChecked"],228);self.assertEqual(s["alignedSynthetic"]["symbols"],38)
  self.assertEqual(s["q102ClockStatus"]["BLOCKED_REQUIRED_225D_SOURCE"],7818)
  self.assertEqual(s["v52CoverageRows"],525600)
if __name__=="__main__":unittest.main()
