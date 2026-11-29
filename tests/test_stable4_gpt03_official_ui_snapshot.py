import json,unittest
from scripts.research.stable4_gpt03_official_ui_snapshot import audit
class OfficialUISnapshot(unittest.TestCase):
    def test_derived_snapshot_never_certifies_owner(self):
        raw=json.dumps({"source":"aster-official-userTrades","entries":[{"tradeId":"9007199254740993","orderId":"1","strategyId":"V12","executedAt":"2026-08-20T00:00:00Z","walletAddress":"DO_NOT_EXPORT","positionVerified":True}]}).encode()
        d=audit(raw)
        self.assertEqual(d["idSchema"]["tradeId"]["aboveJsSafeIntegerRows"],1)
        self.assertEqual(d["completeRawTradeSchemaRows"],0)
        self.assertFalse(d["ownerCertified"])
        self.assertFalse(d["fullWindowCertified"])
        self.assertNotIn("DO_NOT_EXPORT",json.dumps(d))
        self.assertNotIn("9007199254740993",json.dumps(d))
