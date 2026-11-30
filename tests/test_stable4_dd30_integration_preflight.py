import importlib.util
import pathlib
import unittest


ROOT = pathlib.Path(__file__).resolve().parents[1]
SCRIPT = ROOT / "scripts" / "research" / "stable4_dd30_integration_preflight.py"


def load_module():
    spec = importlib.util.spec_from_file_location("stable4_dd30_integration_preflight", SCRIPT)
    module = importlib.util.module_from_spec(spec)
    assert spec and spec.loader
    spec.loader.exec_module(module)
    return module


class Stable4Dd30IntegrationPreflightTest(unittest.TestCase):
    def test_preflight_fails_closed_on_blockers_and_zero_mutations(self):
        self.assertTrue(SCRIPT.is_file(), "integration preflight is not present")
        module = load_module()
        evidence = {
            "targetSha": "a" * 40,
            "goalPlanSha256": "b" * 64,
            "executionPlanSha256": "c" * 64,
            "ciRunId": "12345",
            "ordersEnabled": False,
            "globalHold": {"active": True, "digestBefore": "hold", "digestAfter": "hold"},
            "signedGetsBefore": 3,
            "signedGetsAfter": 3,
            "orders": 0,
            "cancels": 0,
            "positionChanges": 0,
            "sharedRiskSingleWriter": True,
            "postCutoverCycles": 3,
            "blockers": ["Q102_STRICT_EXIT"],
        }
        result = module.build_preflight(evidence)
        self.assertEqual(result["status"], "BLOCKED")
        self.assertFalse(result["orderAuthority"])
        self.assertFalse(result["executeEligible"])
        self.assertEqual(result["mutationCounters"], {"orders": 0, "cancels": 0, "positionChanges": 0})
        self.assertTrue(result["globalHold"]["digestUnchanged"])

    def test_preflight_rejects_any_nonzero_mutation(self):
        self.assertTrue(SCRIPT.is_file(), "integration preflight is not present")
        module = load_module()
        evidence = {
            "targetSha": "a" * 40,
            "goalPlanSha256": "b" * 64,
            "executionPlanSha256": "c" * 64,
            "ciRunId": "12345",
            "ordersEnabled": False,
            "globalHold": {"active": True, "digestBefore": "hold", "digestAfter": "hold"},
            "signedGetsBefore": 3,
            "signedGetsAfter": 3,
            "orders": 1,
            "cancels": 0,
            "positionChanges": 0,
            "sharedRiskSingleWriter": True,
            "postCutoverCycles": 3,
            "blockers": [],
        }
        with self.assertRaisesRegex(ValueError, "MUTATION_COUNTER_NONZERO"):
            module.build_preflight(evidence)


if __name__ == "__main__":
    unittest.main()

