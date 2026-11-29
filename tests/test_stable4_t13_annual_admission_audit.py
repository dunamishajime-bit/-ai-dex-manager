"""T13 immutable annual modeled admission audit checks; no native or live claims."""
import json,hashlib,pathlib,unittest
ROOT=pathlib.Path(__file__).resolve().parents[1]
DOC=ROOT/"docs/research"
class T13AnnualAudit(unittest.TestCase):
    def test_four_arm_audit(self):
        a=json.loads((DOC/"STABLE4_T13_ANNUAL_ADMISSION_AUDIT_20261129.json").read_bytes())
        baseline=(DOC/"STABLE4_T14_FROZEN_ANNUAL_FOUR_ARM_20261129.json").read_bytes()
        rerun=(DOC/"STABLE4_T13_ANNUAL_REEXECUTION_20261129.json").read_bytes()
        r=json.loads(rerun);b=json.loads(baseline)
        self.assertEqual(hashlib.sha256(rerun).hexdigest(),a["sourceReportSha256"])
        self.assertFalse(a["orderAuthority"]);self.assertFalse(a["currentNativeBtComplete"])
        self.assertEqual(set(a["arms"]),set(b["arms"]))
        for k,x in a["arms"].items():
            self.assertEqual(r["arms"][k]["result"],b["arms"][k]["result"])
            self.assertTrue(x["referenceResultExact"])
            self.assertEqual(x["admissions"],sum(b["arms"][k]["result"]["admitted_by_runner"].values()))
            self.assertEqual(x["ddAtAdmission"],{"runnerAbove30":0,"accountAbove30":0})
            self.assertEqual(x["maxSameClockEntries"],3)
            mode,fee=k.split("/")
            csvname=f"R21_ONE_{fee}BPS_T13_ADMISSION_AUDIT.csv"
            self.assertEqual(r["arms"][k]["ledgerHashes"][csvname]["sha256"],x["auditCsvSha256"])
            for cap,count in zip(("crypto","stock","total","v4"),(1,0,4,1 if fee=="10" else 2) if mode=="CURRENT_EQUITY" else (0,0,0,0)):
                self.assertEqual(x["gross"][cap]["crossedAtEntry"],count)
        self.assertEqual(sum(x["admissions"] for x in a["arms"].values()),4861)
if __name__=="__main__":unittest.main()
