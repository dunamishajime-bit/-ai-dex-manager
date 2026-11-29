"""Immutable corrected annual research evidence, not current-native approval."""
import json,hashlib,pathlib,unittest,ast
ROOT=pathlib.Path(__file__).resolve().parents[1]
DOC=ROOT/"docs/research"
class T13CorrectedAnnual(unittest.TestCase):
    def test_strict_replay_evidence(self):
        p=DOC/"STABLE4_T13_CORRECTED_ANNUAL_20261129.json"
        r=json.loads(p.read_bytes());a=json.loads((DOC/"STABLE4_T13_CORRECTED_ANNUAL_20261129_LEDGER_AUDIT.json").read_bytes())
        base=DOC/"STABLE4_T14_FROZEN_ANNUAL_FOUR_ARM_20261129.json"
        self.assertEqual(hashlib.sha256(base.read_bytes()).hexdigest(),r["baselineReportSha256"])
        self.assertEqual(hashlib.sha256(p.read_bytes()).hexdigest(),a["sourceReportSha256"])
        self.assertFalse(r["currentNativeBtComplete"]);self.assertFalse(r["orderAuthority"]);self.assertFalse(a["nativeCertified"])
        self.assertEqual(set(r["arms"]),set(a["arms"]))
        self.assertEqual(sum(x["admissions"] for x in a["arms"].values()),4751)
        for k,x in a["arms"].items():
            self.assertEqual(x["entryCapBreaches"],0);self.assertEqual(x["mtmRows"],105121)
            self.assertEqual(x["maxFillComponentError"],0)
            self.assertAlmostEqual(x["maxDdPct"],r["arms"][k]["result"]["max_hourly_dd_pct"],places=8)
            for cap,limit in (("crypto",3.),("stock",4.),("total",4.25),("v4",2.)):
                self.assertLessEqual(x["maxAfterEntry"][cap],limit+1e-9)
        self.assertGreater(a["arms"]["CURRENT_EQUITY/30"]["markedGrossBreachRows"]["crypto"],0)
    def test_research_scripts_parse(self):
        for f in ("stable4_t13_corrected_annual.py","stable4_t13_corrected_ledger_audit.py"):
            ast.parse((ROOT/"scripts/research"/f).read_text(encoding="utf-8-sig"))
if __name__=="__main__":unittest.main()
