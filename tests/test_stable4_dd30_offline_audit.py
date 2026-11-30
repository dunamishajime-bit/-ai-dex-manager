import importlib.util
import pathlib
import unittest


ROOT = pathlib.Path(__file__).resolve().parents[1]
SCRIPT = ROOT / "scripts" / "research" / "stable4_dd30_offline_audit.py"


def load_module():
    spec = importlib.util.spec_from_file_location("stable4_dd30_offline_audit", SCRIPT)
    module = importlib.util.module_from_spec(spec)
    assert spec and spec.loader
    spec.loader.exec_module(module)
    return module


class Stable4Dd30OfflineAuditTest(unittest.TestCase):
    def test_audit_does_not_invent_terminal_equity_or_sum_independent_wallets(self):
        self.assertTrue(SCRIPT.is_file(), "offline audit is not present")
        module = load_module()
        manifest = {
            "economics": {
                "initialCapitalJpy": 10000,
                "periodStartUtc": "2025-10-01T00:00:00Z",
                "periodEndUtcExclusive": "2026-10-01T00:00:00Z",
                "feesBps": [10, 30],
                "gross": {"crypto": 3.0, "stock": 4.0, "total": 4.25},
                "sharedRiskDailyLossPct": 7.5,
                "v4NewEntryDrawdownStopPct": 30.0,
            },
            "v4": {"recoveredUnionCandidates": 1481},
            "q102": {"readyClocks": 942, "blockedClocks": 7818, "strictDeadlineUnresolved": 34},
            "v52": {"classification": "reference-yahoo-not-executable-l2"},
        }
        reconciliation = {"pengu": {"candidateCount": 80}}
        audit = module.build_offline_audit(manifest, reconciliation)
        self.assertFalse(audit["account"]["sharedWalletComputed"])
        self.assertFalse(audit["runners"]["Q102"]["terminalEquityAvailable"])
        self.assertEqual(audit["runners"]["Q102"]["blockedClocks"], 7818)
        self.assertEqual(audit["runners"]["V52"]["executionClass"], "reference-only")
        self.assertTrue(audit["risk"]["ddOvershootRetained"])
        self.assertFalse(audit["risk"]["postLatchAdmissionsCertified"])
        self.assertFalse(audit["productionApplicability"]["orderAuthority"])


if __name__ == "__main__":
    unittest.main()

