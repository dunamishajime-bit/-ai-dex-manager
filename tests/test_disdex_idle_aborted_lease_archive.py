import copy
import hashlib
import json
import pathlib
import sys
import unittest
from unittest.mock import Mock, patch

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parents[1] / "scripts/ops/deploy"))
import disdex_idle_aborted_lease_archive as repair


class ProtectedAccountTests(unittest.TestCase):
    def setUp(self):
        self.ledger = {
            "schema": 2, "releaseSha": repair.SOURCE,
            "state": {"legs": {"leg": {"id": "leg", "qty": 0.4, "status": "OPEN",
                                       "candidate": {"symbol": "AAVEUSDT", "effectiveSide": "SHORT"}}}},
            "protections": {"leg": {"legId": "leg", "phase": "STOP_CONFIRMED", "protectedQty": 0.4,
                                    "stopClientOrderId": repair.STOP_CLIENT_ID}},
            "intents": {repair.STOP_CLIENT_ID: {"legId": "leg", "stage": "ACKNOWLEDGED",
                                                "action": "STOP", "clientOrderId": repair.STOP_CLIENT_ID}},
        }
        self.venue = {
            "positions": [{"symbol": "AAVEUSDT", "positionSide": "BOTH", "positionAmt": -0.4}],
            "openOrders": [{"symbol": "AAVEUSDT", "side": "BUY", "type": "STOP_MARKET", "status": "NEW",
                            "reduceOnly": True, "origQty": "0.4", "executedQty": "0",
                            "clientOrderId": repair.STOP_CLIENT_ID}],
        }

    def test_exact_runtime_in_candidate_and_owner_campaign(self):
        repo = pathlib.Path(__file__).resolve().parents[1]
        raw = (repo / repair.PLAN_ROOT / "plan.json").read_bytes().replace(b"\r\n", b"\n")
        plan = json.loads(raw)
        goal = repo / "docs/implementation/goal-campaigns/5b5c4f17-c6ea-4d3d-9c66-69c4986b6a89.json"
        approval = json.loads(goal.read_bytes())
        self.assertEqual(plan["sourceSha"], repair.SOURCE)
        self.assertEqual(approval["runtimeSourceSha"], repair.SOURCE)
        self.assertEqual(approval["executionPlanSha256"], hashlib.sha256(raw).hexdigest())
        self.assertIs(approval["ordersEnabled"], False)

    def test_exact_v4_position_and_stop_are_protected(self):
        self.assertEqual(repair.verify_inventory(self.ledger, self.venue), 1)

    def test_flat_venue_requires_no_orders(self):
        self.assertEqual(repair.verify_inventory(self.ledger, {"positions": [], "openOrders": []}), 0)
        broken = {**self.venue, "positions": []}
        with self.assertRaises(ValueError):
            repair.verify_inventory(self.ledger, broken)

    def test_refuses_missing_mismatched_or_partial_stop(self):
        for field, value in {"reduceOnly": False, "side": "SELL", "type": "LIMIT", "origQty": "0.3",
                             "status": "PARTIALLY_FILLED", "executedQty": "0.1",
                             "clientOrderId": "another-owner"}.items():
            inventory = copy.deepcopy(self.venue)
            inventory["openOrders"][0][field] = value
            with self.subTest(field=field), self.assertRaises(ValueError):
                repair.verify_inventory(self.ledger, inventory)
        with self.assertRaises(ValueError):
            repair.verify_inventory(self.ledger, {**self.venue, "openOrders": []})

    def test_refuses_unknown_intent_or_other_position(self):
        ledger = copy.deepcopy(self.ledger)
        ledger["intents"]["unknown"] = {"stage": "UNKNOWN"}
        with self.assertRaises(ValueError):
            repair.verify_inventory(ledger, self.venue)
        inventory = copy.deepcopy(self.venue)
        inventory["positions"].append({"symbol": "ETHUSDT", "positionAmt": 0.4})
        with self.assertRaises(ValueError):
            repair.verify_inventory(self.ledger, inventory)


    def test_archive_waits_for_three_reads_and_signature(self):
        state = ({"sha256": "a" * 64}, b"exact lease", repair.json.dumps(self.ledger).encode(), "12", "34")
        snapshots = [{**self.venue, "observedAt": i} for i in (10001, 10002, 10003)]
        signature = Mock()
        receipt = Mock()
        with (
            patch.object(repair, "check_state", return_value=state),
            patch.object(repair.gate, "_signed_account_get", side_effect=snapshots) as venue,
            patch.object(repair.gate, "_now_ms", return_value=10009),
            patch.object(repair.gate, "trusted_dir"),
            patch.object(repair, "sync_directory"),
            patch.object(repair, "read_known_file", return_value=state[:2]),
            patch.object(repair, "emit", receipt),
            patch.object(repair.os, "rename") as move,
        ):
            def assert_signed(*_):
                signature.assert_called_once()
                self.assertEqual(venue.call_count, 3)
            move.side_effect = assert_signed
            repair.archive_exact({}, "9871", signature)
            self.assertEqual(move.call_count, 1)
            self.assertEqual(receipt.call_args.kwargs["ordersSent"], 0)
            self.assertEqual(receipt.call_args.kwargs["positions"], 1)

    def test_venue_change_leaves_expired_lock_for_review(self):
        state = ({}, b"exact lease", repair.json.dumps(self.ledger).encode(), "12", "34")
        samples = [{**self.venue, "observedAt": i} for i in (10001, 10002)]
        samples.append({"positions": [], "openOrders": [], "observedAt": 10003})
        sign = Mock()
        with (
            patch.object(repair, "check_state", return_value=state),
            patch.object(repair.gate, "_signed_account_get", side_effect=samples),
            patch.object(repair.gate, "_now_ms", return_value=10009),
            patch.object(repair.os, "rename") as move,
            self.assertRaisesRegex(ValueError, "IDLE_ABORTED_VENUE_CHANGED"),
        ):
            repair.archive_exact({}, "9871", sign)
        sign.assert_not_called()
        move.assert_not_called()


if __name__ == "__main__":
    unittest.main()
