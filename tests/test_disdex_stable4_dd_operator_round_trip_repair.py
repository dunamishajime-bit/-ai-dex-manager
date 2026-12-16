import copy
import json
import sys
import unittest
from pathlib import Path
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts/ops/deploy"))
import disdex_stable4_dd_operator_round_trip_repair as repair


def witness():
    opened, closed = repair.PLAN["tradeCommitments"]
    first = repair.PLAN["queryStartMs"] + 1000
    return {"symbol": repair.PLAN["symbol"],
            "opening": {**opened, "side": "SELL", "atMs": first, "quantity": 4, "price": 7},
            "closing": {**closed, "side": "BUY", "atMs": first + 10_000, "quantity": 4, "price": 6}}


class OperatorRoundTripTests(unittest.TestCase):
    def test_group_writable_accounting_snapshot_and_restore(self):
        archive = Path("/tmp/operator-recovery")
        metadata = {"uid": 1000, "gid": 1000, "mode": 0o660}
        live = {path.name: (metadata, path.name.encode()) for path in repair.ACCOUNTING_FILES}
        originals = live.copy()
        backups = {}

        def install_exact(path, raw, *, mode):
            self.assertEqual(mode, 0o400)
            backups[path] = raw

        def root_bytes(path, mode):
            self.assertEqual(mode, 0o400)
            return backups[path]

        def restore_one(path, raw, previous):
            live[path.name] = previous, raw

        with (
            patch.object(repair, "read_accounting_file", side_effect=lambda name, **_: live[name]),
            patch.object(repair.gate, "install_exact", side_effect=install_exact),
            patch.object(repair, "root_bytes", side_effect=root_bytes),
            patch.object(repair, "sync_directory"),
            patch.object(repair, "restore_one", side_effect=restore_one) as restore,
        ):
            snapshot = repair.snapshot_accounting(archive)
            live["dd-ledger.json"] = metadata, b"new ledger"
            repair.restore_accounting(archive, snapshot)
            self.assertEqual(live, originals)
            restore.assert_called_once_with(repair.STATE / "dd-ledger.json", b"dd-ledger.json", metadata)

            backups[archive / "private-book.json"] = b"tampered"
            live["dd-ledger.json"] = metadata, b"another ledger"
            restore.reset_mock()
            with self.assertRaisesRegex(RuntimeError, "DD_OPERATOR_ACCOUNTING_BACKUP_CHANGED"):
                repair.restore_accounting(archive, snapshot)
            restore.assert_not_called()

    def test_exact_signed_closed_pair_is_encoded_as_operator_proof(self):
        baseline_at = repair.PLAN["queryStartMs"] - 1000
        result = json.loads(repair.build_proof(witness(), repair.PLAN, "123", baseline_at))
        self.assertEqual(result["schema"], "stable4-dd-operator-round-trips/v1")
        self.assertEqual(result["baselineAt"], baseline_at)
        self.assertNotIn("runner", result["trades"][0])
        self.assertEqual(result["trades"][0]["closing"]["quantity"], result["trades"][0]["opening"]["quantity"])

    def test_ambiguous_unmatched_and_partial_fills_fail_closed(self):
        baseline_at = repair.PLAN["queryStartMs"] - 1000
        for item in ({"quantity": 3}, {"side": "SELL"}, {"orderSha256": "0" * 64},
                     {"atMs": repair.PLAN["queryEndMs"] + 1}):
            with self.subTest(item=item):
                row = witness()
                row["closing"].update(item)
                with self.assertRaises(RuntimeError):
                    repair.build_proof(row, repair.PLAN, "123", baseline_at)

    def test_wrong_root_plan_cannot_begin_preflight(self):
        plan = copy.deepcopy(repair.PLAN)
        plan["writerRuntimeSha"] = "0" * 40
        with patch.object(repair, "checked_release") as check:
            with self.assertRaisesRegex(RuntimeError, "DD_OPERATOR_EXACT_PLAN_REQUIRED"):
                repair.repair_operator_round_trip(plan,None,"123",preview=True,reauthorize=None)
        check.assert_not_called()

    def test_preview_does_not_install_proof_or_restart_writer(self):
        plan = repair.PLAN
        unit_bytes = b"trusted previous writer unit"
        release = Path("/tmp") / plan["writerRuntimeSha"]
        with (
            patch.object(repair, "checked_release", return_value=release),
            patch.object(repair, "fixed_state"),
            patch.object(repair, "read_current_writer_unit", return_value=unit_bytes),
            patch.object(repair, "pinned_unit", return_value=unit_bytes),
            patch.object(repair, "digest", return_value=plan["priorUnitSha256"]),
            patch.object(repair, "read_known_file", return_value=(None,None)),
            patch.object(repair, "writer_pid", return_value=251),
            patch.object(repair, "root_bytes", return_value=json.dumps(
                {"releaseSha": plan["accountingSourceSha"], "atMs": plan["queryStartMs"] - 1000}
            ).encode()),
            patch.object(repair.gate, "_safe_flat_get", side_effect=[{"observedAt": 1},{"observedAt": 2},{"observedAt": 3}]),
            patch.object(repair, "prove_round_trip", return_value=b"root-only proof"),
            patch.object(repair, "capture_preview", return_value={"operatorFills": 2}),
            patch.object(repair, "restore_one") as install,
            patch.object(repair, "run") as systemd,
        ):
            result = repair.repair_operator_round_trip(plan,None,"123",preview=True,reauthorize=None)
        self.assertEqual(result["status"], "DD_OPERATOR_ROUND_TRIP_PREFLIGHT_PASS")
        self.assertEqual(result["signedGets"], 3)
        self.assertEqual(result["ordersSent"], 0)
        install.assert_not_called()
        systemd.assert_not_called()


if __name__ == "__main__":
    unittest.main()
