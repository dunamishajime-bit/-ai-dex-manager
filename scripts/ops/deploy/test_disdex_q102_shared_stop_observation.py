from copy import deepcopy
from decimal import Decimal
import os
import sys
import types
import unittest
from unittest.mock import patch

if os.name == "nt":
    sys.modules.setdefault("fcntl", types.ModuleType("fcntl"))

import disdex_q102_shared_stop_observation as monitor


class Q102SharedStopObservationTest(unittest.TestCase):
    def setUp(self):
        self.proof = ("OPUSDT", 1, Decimal("4.25"), Decimal("1.35"), "q102-stop-x", "12345",
                      Decimal("1.4"), Decimal("5"), Decimal("0.75"), "PARTIALLY_FILLED")
        self.snapshot = {"schema": "resident-stop-observation/v1", "ok": True, "readOnly": True,
                         "runtimeSha": monitor.WRITER_SHA, "ownerShaByStrategy": {"Q102": monitor.q102.Q102_SHA},
                         "checkedAt": 200, "ordersSent": 0, "cancelsSent": 0, "unprotectedCount": 0,
                         "positions": [{"symbol": "OPUSDT", "positionSide": "SHORT", "strategy": "Q102",
                                        "protected": True, "readBackStatus": "VERIFIED", "quantity": 4.25,
                                        "orders": [{"clientOrderId": "q102-stop-x", "orderId": 12345, "side": "BUY",
                                                    "reduceOnly": True, "status": "PARTIALLY_FILLED",
                                                    "quantity": 4.25, "stopPrice": 1.4}]}]}

    def test_signed_projection_scopes_the_matching_stop_and_current_snapshot(self):
        with patch.object(monitor.boot, "now", return_value=300):
            self.assertTrue(monitor.check_snapshot(self.snapshot, self.proof, 190))
            self.assertFalse(monitor.check_snapshot(self.snapshot, self.proof, 201))
            for key, value in (("stopPrice", 1.41), ("quantity", 4.0), ("reduceOnly", False), ("orderId", 23456)):
                with self.subTest(key=key):
                    changed = deepcopy(self.snapshot)
                    changed["positions"][0]["orders"][0][key] = value
                    self.assertFalse(monitor.check_snapshot(changed, self.proof, 190))
            changed = deepcopy(self.snapshot)
            changed["ownerShaByStrategy"]["Q102"] = "a" * 40
            self.assertFalse(monitor.check_snapshot(changed, self.proof, 190))

    def test_exact_module_and_no_order_authority_are_bound_into_the_plan(self):
        prior = monitor.expected_plan(b"module")
        self.assertNotEqual(prior, monitor.expected_plan(b"changed"))
        self.assertFalse(prior["ordersEnabled"])
        self.assertTrue(prior["preserveGlobalHold"])
        self.assertTrue(prior["preserveExistingStops"])
        self.assertEqual(prior["ordersSent"], 0)
