"""Regression tests for readiness assets required by the live bundle gate.

The scoped order-enable executor must fail closed when these files are absent,
but a candidate release must carry the reviewed, non-order-enabling readiness
artifacts so the gate can evaluate the release deterministically.
"""
from __future__ import annotations

import json
from pathlib import Path
import unittest


ROOT = Path(__file__).resolve().parents[2]
ASSETS = {
    "current": ROOT / "docs/production/current-implementation-readiness.json",
    "v4": ROOT / "docs/production/v12-v4-implementation-readiness.json",
}


class Stable4BundleReadinessAssetTests(unittest.TestCase):
    def test_candidate_release_contains_reviewed_readiness_assets(self) -> None:
        for name, path in ASSETS.items():
            with self.subTest(asset=name):
                self.assertTrue(path.is_file(), f"missing readiness asset: {path}")
                value = json.loads(path.read_text(encoding="utf-8"))
                self.assertEqual(
                    value.get("schema"),
                    "disdex-current-implementation-readiness/v1",
                )
                self.assertEqual(value.get("implementationStatus"), "READY")
                self.assertFalse(value.get("ordersEnabled"))
                self.assertEqual(value.get("status"), "BLOCKED")
                self.assertIn("OPERATOR_LIVE_ACTIVATION_REQUIRED", value.get("blockers", []))


if __name__ == "__main__":
    unittest.main()
