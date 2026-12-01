import json
import tempfile
import unittest
from pathlib import Path

from scripts.research.stable4_dd30_final_integration_manifest import build_manifest


class Stable4Dd30FinalIntegrationManifestTest(unittest.TestCase):
    def test_diverged_research_branch_is_fail_closed(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            (root / "lib").mkdir()
            (root / "lib" / "v12-v4-core-candidate.ts").write_text("candidate", encoding="utf-8")
            manifest = build_manifest(root)

        self.assertFalse(manifest["divergence"]["researchBranchIsDirectDescendant"])
        self.assertFalse(manifest["divergence"]["wholeBranchMergeAllowed"])
        self.assertFalse(manifest["orderAuthority"])
        self.assertFalse(manifest["releaseRecommended"])
        self.assertIn("Q102_STRICT_DEADLINE_EXIT_UNRESOLVED", manifest["blockers"])

    def test_source_pins_and_evidence_counts_are_explicit(self):
        manifest = build_manifest(Path(__file__).resolve().parents[1])
        self.assertEqual(manifest["sourceShas"]["latest_research"], "2f18e00f540c49173ab9330e1c69a6e7b32fe1f1")
        self.assertEqual(manifest["evidence"]["v4CandidateUnion"], 1481)
        self.assertEqual(manifest["evidence"]["v52UnavailableRows"], 87578)
        self.assertEqual(manifest["evidence"]["officialMtmSignedRows"], 0)

    def test_manifest_is_json_serializable(self):
        manifest = build_manifest(Path(__file__).resolve().parents[1])
        self.assertEqual(json.loads(json.dumps(manifest))["schema"], "stable4-dd30-final-integration-manifest/v1")


if __name__ == "__main__":
    unittest.main()


