"""Check published T14 research evidence; no market fetch or trading operations."""
import hashlib,json,math,pathlib,unittest,ast
ROOT=pathlib.Path(__file__).resolve().parents[1]
DOC=ROOT/"docs/research"
REPORT=DOC/"STABLE4_T14_FROZEN_ANNUAL_FOUR_ARM_20261129.json"
AUDIT=DOC/"STABLE4_T14_FROZEN_ANNUAL_LEDGER_AUDIT_20261129.json"
class T14FrozenAnnualEvidence(unittest.TestCase):
    def test_scope_and_hash(self):
        a=json.loads(REPORT.read_bytes()); b=json.loads(AUDIT.read_bytes())
        self.assertEqual(hashlib.sha256(REPORT.read_bytes()).hexdigest(),b["reportSha256"])
        self.assertFalse(a["currentNativeBtComplete"]); self.assertFalse(a["officialFillsCertified"]); self.assertFalse(a["orderAuthority"])
        self.assertFalse(b["currentNativeBtComplete"]);self.assertFalse(b["orderAuthority"])
        self.assertEqual(sum(a["candidateCounts"].values()),2083)
        self.assertEqual(a["candidateCounts"]["IDLE"],197)
        self.assertEqual(a["initialCapitalJPY"],10000)
        self.assertEqual(a["grossCaps"],{"crypto":3.0,"stock":4.0,"total":4.25})
        self.assertEqual(a["periodUtc"],["2025-10-01T00:00:00Z","2026-10-01T00:00:00Z"])
    def test_four_arms_and_mtm(self):
        a=json.loads(REPORT.read_bytes());b=json.loads(AUDIT.read_bytes())
        expected={"CURRENT_EQUITY/10":(22247848.470790964,-22.211052959077193,1082),"CURRENT_EQUITY/30":(6574419.518648017,-23.086190282664422,1080),"FIXED_INITIAL/10":(98030.63862111376,-13.553129520281004,1348),"FIXED_INITIAL/30":(83712.49134509904,-14.406808709492648,1347)}
        self.assertEqual(set(a["arms"]),set(expected));self.assertEqual(set(b["arms"]),set(expected))
        for key,(equity,dd,closed) in expected.items():
            s=a["arms"][key]["result"];r=b["arms"][key]
            self.assertAlmostEqual(s["final_compounded_jpy"],equity,places=6)
            self.assertAlmostEqual(r["maxDdPctRecomputed"],dd,places=8)
            self.assertEqual(s["modeled_fills"],closed);self.assertEqual(r["closed"],closed)
            self.assertEqual(r["admitted"],closed+1);self.assertEqual(r["terminalOpenCount"],1)
            self.assertEqual(r["mtmRows"],105121);self.assertEqual(r["mtmStepSecondsCounts"],{"300":105120})
            self.assertEqual(r["missingMtmRows"],0)
            self.assertEqual(r["missingOrNonfiniteGrossRows"],0)
            self.assertLess(r["maximumClosedFillComponentErrorJpy"],1e-6)
            self.assertEqual(len(a["arms"][key]["ledgerHashes"]),10)
        self.assertGreater(b["arms"]["CURRENT_EQUITY/30"]["markedGrossBreachRows"]["crypto_gross_x"],0)
        self.assertEqual(b["arms"]["FIXED_INITIAL/10"]["markedGrossBreachRows"]["crypto_gross_x"],0)
    def test_runner_source_files_parse(self):
        for name in ("stable4_t14_frozen_annual_four_arm.py","stable4_t14_frozen_annual_ledger_audit.py"):
            ast.parse((ROOT/"scripts/research"/name).read_text(encoding="utf-8-sig"))
if __name__=="__main__":unittest.main()
