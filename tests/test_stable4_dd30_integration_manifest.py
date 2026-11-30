import importlib.util
import pathlib
import unittest


ROOT = pathlib.Path(__file__).resolve().parents[1]
SCRIPT = ROOT / "scripts" / "research" / "stable4_dd30_integration_manifest.py"


def load_builder():
    spec = importlib.util.spec_from_file_location("stable4_dd30_integration_manifest", SCRIPT)
    module = importlib.util.module_from_spec(spec)
    assert spec and spec.loader
    spec.loader.exec_module(module)
    return module


class Stable4Dd30IntegrationManifestTest(unittest.TestCase):
    def test_manifest_freezes_pinned_research_and_certification_boundaries(self):
        self.assertTrue(SCRIPT.is_file(), "manifest builder is not present")
        manifest = load_builder().build_manifest()

        self.assertEqual(manifest["baseSha"], "41a7674285f6db85714d7030beac9c7c458655ff")
        self.assertEqual(
            manifest["sources"],
            {
                "gpt01": "2e15f95b0951748f0b1ae48c95c8be1303233014",
                "gpt02": "da2ba1fa537efb637d28495403086fbe82269cc4",
                "gpt03": "fd6ff9eeb46339e9a90e853fa65d7ee457e56852",
                "gpt04": "cc5c7715fb3235ad67f8460a76ff3508a198ec85",
            },
        )
        self.assertEqual(manifest["v4"]["recoveredUnionCandidates"], 1481)
        self.assertEqual(manifest["v4"]["recoveredNewCandidates"], 17)
        self.assertEqual(manifest["v4"]["recoveredLateObservations"], 1)
        self.assertEqual(manifest["v4"]["nativeInternalErrors"], 34)
        self.assertEqual(manifest["q102"]["readyClocks"], 942)
        self.assertEqual(manifest["q102"]["blockedClocks"], 7818)
        self.assertEqual(manifest["idle"]["missingTaoH1Clocks"], 1338)
        self.assertEqual(manifest["v52"]["unavailableL2Files"], 87578)
        self.assertEqual(
            manifest["certification"]["blockers"],
            ["Q102_STRICT_EXIT", "H48_SIZING", "V52_L2", "OFFICIAL_MTM", "RISK_OUTCOME"],
        )
        self.assertFalse(manifest["certification"]["releaseRecommended"])
        self.assertFalse(manifest["certification"]["orderAuthority"])


if __name__ == "__main__":
    unittest.main()

