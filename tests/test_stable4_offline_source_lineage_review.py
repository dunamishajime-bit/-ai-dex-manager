import shutil
import tempfile
import unittest
from pathlib import Path
from scripts import stable4_offline_source_lineage_review as review
from scripts.ops.deploy import stable4_dd30_integrated_source_gate as old_gate

class OfflineSourceLineageTests(unittest.TestCase):
    def test_exact_review_never_authorizes(self):
        r=review.verify()
        self.assertEqual((r["historicalCount"],r["expandedCount"],r["historicalDrift"],r["expandedDrift"]),(23,32,6,9))
        for k in ("orderAuthority","productionEligible","formalApproval"):
            self.assertIs(r[k],False)

    def test_original_formal_gate_still_rejects_current_candidate(self):
        with self.assertRaisesRegex(AssertionError,"INTEGRATED_SOURCE_SHA_MISMATCH"):
            old_gate.verify(review.ROOT)

    def test_missing_original_or_altered_review_evidence_refused(self):
        with tempfile.TemporaryDirectory() as d:
            root=Path(d)
            p=root/review.FOLDER/"source-lineage-audit.json"
            p.parent.mkdir(parents=True)
            p.write_bytes(b"{}")
            with self.assertRaisesRegex(ValueError,"AUDIT_DIGEST_MISMATCH"):
                review.verify(root)

if __name__=="__main__":
    unittest.main()
