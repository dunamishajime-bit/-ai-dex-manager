import importlib.util
import pathlib
import unittest


ROOT = pathlib.Path(__file__).resolve().parents[1]
SCRIPT = ROOT / "scripts" / "research" / "stable4_dd30_runner_gate_registry.py"


def load_module():
    spec = importlib.util.spec_from_file_location("stable4_dd30_runner_gate_registry", SCRIPT)
    module = importlib.util.module_from_spec(spec)
    assert spec and spec.loader
    spec.loader.exec_module(module)
    return module


class Stable4Dd30RunnerGateRegistryTest(unittest.TestCase):
    def test_secondary_runner_and_private_data_gates_are_not_promoted(self):
        self.assertTrue(SCRIPT.is_file(), "runner gate registry is not present")
        module = load_module()
        manifest = {
            "hype": {"candidateCount": 27, "mockTestsPassed": 61, "grossCap": 1.5},
            "idle": {"missingTaoH1Clocks": 1338, "unknownCandidates": 60},
            "fet": {"maxHoldHours": 24, "cooldownHours": 24},
            "q102": {"blockedClocks": 7818, "strictDeadlineUnresolved": 34},
            "v52": {"annualExpectedL2Files": 87600, "verifiedL2Files": 22, "unavailableL2Files": 87578},
            "officialMtm": {"recoveredRawRows": 0, "fundingOwnerUnresolved": 26},
        }
        registry = module.build_runner_gate_registry(manifest)
        self.assertEqual(registry["HYPE"]["status"], "candidate-only")
        self.assertEqual(registry["HYPE"]["mockTestsPassed"], 61)
        self.assertFalse(registry["HYPE"]["exactQuantityProvenance"])
        self.assertEqual(registry["IDLE"]["missingTaoH1Clocks"], 1338)
        self.assertEqual(registry["FET"]["maxHoldHours"], 24)
        self.assertEqual(registry["Q102"]["strictDeadlineUnresolved"], 34)
        self.assertEqual(registry["V52"]["unavailableL2Files"], 87578)
        self.assertEqual(registry["OFFICIAL_MTM"]["recoveredRawRows"], 0)
        self.assertFalse(registry["certification"]["orderAuthority"])


if __name__ == "__main__":
    unittest.main()

