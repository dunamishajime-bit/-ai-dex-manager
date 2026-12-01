import unittest

from scripts.research.stable4_dd30_official_mtm_gate import evaluate


class Stable4OfficialMtmGateTest(unittest.TestCase):
    def test_byte_hashed_but_unattested_capture_stays_blocked(self):
        result = evaluate({"schema": "stable4-official-mtm-attestation/v1", "rows": [{"tradeId": "9007199254740993", "orderId": "1"}]})
        self.assertEqual(result["status"], "BLOCKED")
        self.assertIn("MTM_SIGNED_WIRE_PROOF_MISSING", result["blockers"])
        self.assertFalse(result["orderAuthority"])

    def test_exact_string_ids_and_owner_rows_are_required(self):
        result = evaluate({
            "schema": "stable4-official-mtm-attestation/v1",
            "signedWireProof": True,
            "ownerCertified": True,
            "completeHistory": True,
            "rows": [{"tradeId": "9007199254740993", "orderId": "9007199254740994", "ownerVerified": True}],
        })
        self.assertEqual(result["status"], "ELIGIBLE_FOR_FORMAL_MTM_REVIEW")
        self.assertFalse(result["mtmCertified"])
        self.assertFalse(result["orderAuthority"])

    def test_numeric_or_ownerless_row_is_rejected(self):
        result = evaluate({
            "schema": "stable4-official-mtm-attestation/v1",
            "signedWireProof": True,
            "ownerCertified": True,
            "completeHistory": True,
            "rows": [{"tradeId": 12.5, "orderId": "1", "ownerVerified": True}],
        })
        self.assertEqual(result["status"], "BLOCKED")
        self.assertIn("MTM_ID_NOT_EXACT_DECIMAL", result["blockers"])


if __name__ == "__main__":
    unittest.main()


