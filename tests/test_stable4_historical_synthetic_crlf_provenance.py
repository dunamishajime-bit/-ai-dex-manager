import hashlib
import json
import unittest
from pathlib import Path

ROOT=Path(__file__).resolve().parents[1]
RECEIPT=ROOT/"docs/research/STABLE4_HISTORICAL_SYNTHETIC_CRLF_PROVENANCE_20261129.json"
PIN="846786110ba2147e371044d5c19679cabacbd28b7a47062b249da4db8b6e4e5f"

def sha(b): return hashlib.sha256(b).hexdigest()

class HistoricalSyntheticLineEndingTests(unittest.TestCase):
    def test_reproduced_crlf_without_changing_exact_historical_evidence(self):
        raw=RECEIPT.read_bytes()
        self.assertEqual(sha(raw),PIN)
        data=json.loads(raw)
        self.assertEqual(data["status"],"HISTORICAL_CRLF_REPRODUCED_REVIEW_ONLY")
        for key in ("currentSourceFullBt","historicalExactGateChanged","orderAuthority","productionEligible"):
            self.assertIs(data[key],False)
        self.assertEqual(len(data["rows"]),2)
        for row in data["rows"]:
            p=ROOT/row["path"]
            self.assertTrue(p.is_file() and not p.is_symlink() and p.resolve().is_relative_to(ROOT))
            b=p.read_bytes()
            self.assertNotIn(b"\r",b)
            self.assertEqual(sha(b),row["gitExactSha256"])
            self.assertNotEqual(sha(b),row["historicalWindowsCrlfSha256"])
            self.assertEqual(sha(b.replace(b"\n",b"\r\n")),row["historicalWindowsCrlfSha256"])
            self.assertNotEqual(sha((b+b" ").replace(b"\n",b"\r\n")),row["historicalWindowsCrlfSha256"])
            self.assertIs(row["exactHistoricalBytesMatch"],False)
            self.assertIs(row["reconstructedHistoricalBytesMatch"],True)
