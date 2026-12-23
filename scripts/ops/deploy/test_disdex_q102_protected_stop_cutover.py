import copy
from pathlib import Path
from types import SimpleNamespace
import unittest
from unittest.mock import MagicMock, patch

from disdex_aster_capacity_account_lease import LeaseSession
import disdex_q102_protected_stop_cutover as cutover


class ProtectedQ102StopTests(unittest.TestCase):
    def setUp(self):
        own_id = "q102-stop-" + "a" * 22
        self.state = {"version": 1, "strategyId": cutover.Q102, "mode": "LIVE",
                      "runtimeCommitSha": cutover.Q102_SHA, "position": {
                          "symbol": "OPUSDT", "side": -1, "entryPrice": 1.1, "entryTs": 1000,
                          "quantity": 2, "residentStop": {
                              "protected": True, "readBackStatus": "VERIFIED", "symbol": "OPUSDT",
                              "side": "BUY", "orderId": 9, "clientOrderId": own_id,
                              "quantity": 2, "originalQuantity": 2, "stopPrice": 1.155,
                          },
                      }}
        self.inventory = {"positions": [{"symbol": "OPUSDT", "positionAmt": "-2.00",
                                         "positionSide": "BOTH", "entryPrice": "1.10"}],
                          "orders": [{"symbol": "OPUSDT", "orderId": "9", "clientOrderId": own_id,
                                      "side": "BUY", "type": "STOP_MARKET", "status": "NEW", "reduceOnly": True,
                                      "origQty": "2", "executedQty": "0.0", "stopPrice": "1.155"}]}

    def test_signed_exact_owned_stop_proof_ignores_mark_variation(self):
        before = cutover.protection_identity(self.state, self.inventory)
        self.inventory["positions"][0]["markPrice"] = "1.101"
        self.inventory["positions"].append({"symbol": "BTCUSDT", "positionAmt": "0"})
        self.assertEqual(cutover.protection_identity(self.state, self.inventory), before)

    def test_rejects_extra_exposure_pending_position_changes_and_missing_stop(self):
        pos, order = self.inventory["positions"][0], self.inventory["orders"][0]
        for inventory in ({**self.inventory, "positions": [pos, pos]},
                          {**self.inventory, "orders": [order, order]},
                          {**self.inventory, "orders": []},
                          {**self.inventory, "positions": [{**pos, "positionAmt": "-1.5"}]}):
            with self.assertRaisesRegex(ValueError, "Q102_PROTECTED"):
                cutover.protection_identity(self.state, inventory)
        with self.assertRaisesRegex(ValueError, "Q102_PROTECTED_STATE_CHANGED"):
            cutover.protection_identity({**self.state, "pending": {"phase": "submitted"}}, self.inventory)

    def test_requires_both_stop_ids_stop_market_side_price_and_quantity(self):
        for change in ({"orderId": 11}, {"clientOrderId": "q102-stop-" + "b" * 22},
                       {"type": "LIMIT"}, {"reduceOnly": False}, {"side": "SELL"},
                       {"stopPrice": "1.16"}, {"executedQty": "1"}, {"status": "CANCELED"}):
            with self.subTest(change=change):
                broken = copy.deepcopy(self.inventory)
                broken["orders"][0].update(change)
                with self.assertRaisesRegex(ValueError, "Q102_PROTECTED_STOP_IDENTITY_MISMATCH"):
                    cutover.protection_identity(self.state, broken)

    def test_preflight_verifies_venue_while_lease_is_held_and_never_starts_service(self):
        runtime = {"ActiveState": "active", "SubState": "running", "MainPID": "123",
                   "NRestarts": "0", "WorkingDirectory": "/runner", "OrderPermitCurrent": True}
        config = {"runners": [{"scope": cutover.Q102, "artifacts": [], "sha": cutover.Q102_SHA}]}
        lease = MagicMock(spec=LeaseSession)
        lease.__enter__.return_value = lease
        with patch.object(cutover, "account_lease", return_value=lease), \
                patch.object(cutover, "mounted") as mount, \
                patch.object(cutover.boot, "inspect_units", return_value={cutover.Q102: runtime}), \
                patch.object(cutover, "account_proof", return_value=("proof", "state")) as proof, \
                patch.object(cutover.boot, "sysctl") as systemd, \
                patch.object(cutover.gate, "install_exact") as write, \
                patch.object(cutover, "validate_authority") as authorize:
            result = cutover.apply(config, b"boot", b"patch", "a" * 64, SimpleNamespace(mode="preflight", run="1"))
            self.assertEqual(result["status"], "Q102_PROTECTED_PREFLIGHT_PASS")
            proof.assert_called_once_with(lease, config)
            mount.assert_called_once_with(123, cutover.OLD_SHA)
            lease.release.assert_called_once()
            systemd.assert_not_called()
            write.assert_not_called()
            authorize.assert_not_called()

    def test_cutover_checks_same_signed_position_and_stop_before_and_after_start(self):
        runtime = {"ActiveState": "active", "SubState": "running", "MainPID": "123",
                   "NRestarts": "0", "WorkingDirectory": "/runner", "OrderPermitCurrent": True}
        row = {"scope": cutover.Q102, "artifacts": [], "sha": cutover.Q102_SHA}
        config = {"runners": [row]}
        successor = {**runtime, "MainPID": "456"}
        lease = MagicMock(spec=LeaseSession)
        lease.__enter__.return_value = lease
        flow = []
        written = {}

        def systemd(action, *units):
            flow.append((action, units))

        def signed(_lease, active_config):
            flow.append(("signed", len(active_config["runners"][0]["artifacts"])))
            return "same-stop", "state"

        def restore(path, value, _metadata):
            written[path] = value

        def observed(_row, _pid, start, *, capture):
            capture[cutover.Q102] = {"status": "held", "reason": "QUALITY102_CAUSAL_V1_POSITION_HELD"}
            return start

        with patch.object(cutover, "account_lease", return_value=lease), \
                patch.object(cutover, "mounted"), patch.object(cutover, "stopped"), \
                patch.object(cutover.boot, "inspect_units", return_value={cutover.Q102: runtime}), \
                patch.object(cutover.boot, "tick_at", side_effect=observed), \
                patch.object(cutover, "topology", side_effect=[runtime, successor, successor, successor]), \
                patch.object(cutover, "bind_target", return_value=cutover.ARTIFACTS / ("a" * 64) / "runner.ts"), \
                patch.object(cutover, "account_proof", side_effect=signed), \
                patch.object(cutover, "capture_known_files", return_value="snapshot"), \
                patch.object(cutover, "read_known_file", return_value=({"sha256": "state"}, b"state")), \
                patch.object(cutover, "immutable_bytes", side_effect=lambda path, _mode: written.get(path, b"boot")), \
                patch.object(cutover, "restore_one", side_effect=restore), \
                patch.object(cutover.boot, "sysctl", side_effect=systemd), \
                patch.object(cutover.gate, "install_exact"), patch.object(cutover.gate, "trusted_dir"), \
                patch.object(Path, "mkdir"), patch.object(cutover, "validate_authority"):
            receipt = cutover.apply(config, b"boot", b"patch", "a" * 64, SimpleNamespace(mode="apply", run="1"))
        self.assertEqual(receipt["status"], "Q102_PROTECTED_CUTOVER_PASS")
        self.assertEqual(receipt["pid"], 456)
        self.assertEqual(flow, [("signed", 0), ("stop", (cutover.UNIT,)), ("signed", 0),
                                ("daemon-reload", ()), ("start", (cutover.UNIT,)), ("signed", 3)])
        lease.release.assert_called_once()


if __name__ == "__main__":
    unittest.main()
