import hashlib
import json
import os
from pathlib import Path
import sys
from contextlib import ExitStack
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import Mock, patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts/ops/deploy"))
import disdex_q102_dd_close_repair as repair


class Q102DdCloseRepair(unittest.TestCase):
    def witness(self):
        before = {"strategyId": "QUALITY102_CAUSAL_V1", "mode": "LIVE", "version": 1,
                  "runtimeCommitSha": repair.Q102_SOURCE, "updatedAt": 1796922114174,
                  "lastProcessedReferenceTs": 1796922000000, "failures": [{"message": "retained"}],
                  "position": {"symbol": "FETUSDT", "side": -1, "quantity": 776}}
        proof = {"symbol": "FETUSDT", "clientOrderId": "fixture-close", "orderId": "5001", "fillId": "5002",
                 "atMs": repair.FILL_AT, "quantity": 776, "side": "BUY", "price": 0.0883}
        fill_digest = hashlib.sha256(b'["5002","5001"]').hexdigest()
        now = repair.FILL_AT + 10_000
        successor = {key: value for key, value in before.items() if key != "position"}
        successor.update(lastCompletedIdempotencyKey=fill_digest, lastProcessedReferenceTs=repair.FILL_AT,
                         lastReconciledAt=now, updatedAt=now)
        return before, {"proof": proof, "next": successor, "observedAt": now}, fill_digest, now

    def test_exact_fill_only_changes_the_held_record_and_cursor(self):
        state, witness, digest, now = self.witness()
        with patch.object(repair, "FILL_HASH", digest):
            proof, after = repair.validate_witness(state, witness, now)
        self.assertEqual(json.loads(after)["failures"], state["failures"])
        self.assertNotIn("position", json.loads(after))
        self.assertEqual(proof["quantity"], 776)

    def test_wrong_fill_stale_proof_and_extra_state_changes_block(self):
        for alteration in ("proof", "state", "stale"):
            with self.subTest(alteration=alteration):
                state, witness, digest, now = self.witness()
                if alteration == "proof":
                    witness["proof"]["fillId"] = "5003"
                elif alteration == "state":
                    witness["next"]["failures"] = []
                else:
                    now += 61_000
                with patch.object(repair, "FILL_HASH", digest):
                    with self.assertRaisesRegex(RuntimeError, "Q102_DD_"):
                        repair.validate_witness(state, witness, now)

    def test_legacy_proof_is_kept_and_only_matching_baseline_is_accepted(self):
        state, witness, digest, now = self.witness()
        with patch.object(repair, "FILL_HASH", digest):
            proof, _ = repair.validate_witness(state, witness, now)
        baseline_at = 1790000000000
        previous = {"schema": "stable4-dd-owner-manual-close/v1", "baselineAt": baseline_at,
                    "runner": "V4", "symbol": "AAVEUSDT", "orderId": "original"}
        result = repair.append_proof(previous, baseline_at, proof, "12345")
        self.assertEqual(result["proofs"][0], previous)
        self.assertEqual(result["proofs"][1]["runner"], "Q102")
        self.assertEqual(result["proofs"][1]["baselineAt"], baseline_at)
        with self.assertRaisesRegex(RuntimeError, "Q102_DD_"):
            repair.append_proof(previous, baseline_at + 1, proof, "12345")

    def transaction_fixture(self, stack, directory):
        before, witness, fill_digest, now = self.witness()
        files = {
            repair.Q102_STATE: repair.exact_json(before),
            repair.PROOF: repair.exact_json({"schema": "stable4-dd-owner-manual-close/v1", "baselineAt": 1,
                                            "runner": "V4", "symbol": "AAVEUSDT"}),
            repair.BASELINE: repair.exact_json({"atMs": 1}),
        }
        unit = [b"previous writer"]
        archive = Path(directory)
        (archive / "dd-ledger.json").write_text('{"state":{"updatedAt":100},"liveEvidence":{}}', encoding="utf-8")
        commands = []

        def systemctl(*args):
            commands.append(args)
            return {"is-active": "active", "is-enabled": "enabled", "show": "0"}.get(args[1], "")

        def read_file(path, owner):
            return ({"mode": 0o600, "uid": owner, "gid": owner}, files[path])

        def replace_file(path, raw, _metadata):
            files[path] = raw

        def replace_unit(expected, successor):
            self.assertEqual(unit[0], expected)
            unit[0] = successor

        lease = Mock()
        lease.assert_held = Mock()
        lease.__enter__ = Mock(return_value=lease)
        lease.__exit__ = Mock(return_value=False)
        mocks = {
            "FILL_HASH": fill_digest, "Q102_STATE_HASH": repair.digest(files[repair.Q102_STATE]),
            "OLD_PROOF_HASH": repair.digest(files[repair.PROOF]), "BASELINE_HASH": repair.digest(files[repair.BASELINE]),
            "OLD_WRITER_HASH": repair.digest(unit[0]), "RECOVERY": archive, "DD_STATE": archive,
            "verify_writer_release": Mock(return_value=archive), "inspect_unchanged": Mock(return_value="q102.service"),
            "root_bytes": lambda path, *_args, **_kwargs: files[path],
            "read_current_writer_unit": lambda: unit[0], "read_known_file": read_file, "restore_one": replace_file,
            "replace_writer_unit": replace_unit, "signed_witness": Mock(return_value=witness),
            "run": systemctl, "account_lease": Mock(return_value=lease),
            "save_previous_unit": lambda _raw, run: (archive / run).mkdir(),
            "observe_writer": Mock(side_effect=RuntimeError("WRITER_NO_HEALTHY_MARKS")),
        }
        for name, value in mocks.items():
            stack.enter_context(patch.object(repair, name, value))
        stack.enter_context(patch.object(repair.time, "time", return_value=now / 1000))
        return files, unit, commands, lease

    def test_preflight_does_not_take_the_account_lock_or_write(self):
        with TemporaryDirectory() as folder, ExitStack() as stack:
            files, unit, commands, _ = self.transaction_fixture(stack, folder)
            originals = dict(files)
            result = repair.q102_dd_repair(repair.PLAN, Mock(), "123", preview=True, reauthorize=Mock())
            self.assertEqual(result["status"], "Q102_DD_EXTERNAL_CLOSE_PREFLIGHT_PASS")
            self.assertEqual(files, originals)
            self.assertEqual(unit[0], b"previous writer")
            self.assertEqual(commands, [])
            repair.account_lease.assert_not_called()

    @unittest.skipUnless(os.name == "posix", "Root archive fsync uses the Linux file API")
    def test_unhealthy_writer_restores_the_previous_files_and_never_starts_q102(self):
        with TemporaryDirectory() as folder, ExitStack() as stack:
            files, unit, commands, lease = self.transaction_fixture(stack, folder)
            originals = dict(files)
            with self.assertRaisesRegex(RuntimeError, "WRITER_NO_HEALTHY_MARKS"):
                repair.q102_dd_repair(repair.PLAN, Mock(), "123", preview=False, reauthorize=Mock())
            self.assertEqual(files, originals)
            self.assertEqual(unit[0], b"previous writer")
            self.assertFalse(any("q102.service" in command for command in commands))
            lease.assert_held.assert_called()
            lease.release.assert_called_once()
            self.assertTrue((Path(folder) / "123" / "q102.before.json").is_file())

    def test_account_lease_releases_after_success_or_safe_abort_only(self):
        for outcome in ("success", "safe-abort", "uncertain"):
            with self.subTest(outcome=outcome):
                lease = Mock()
                lease.__enter__ = Mock(return_value=lease)
                lease.__exit__ = Mock(return_value=False)
                with patch.object(repair, "account_lease", return_value=lease):
                    if outcome == "success":
                        with repair.repair_account_lease("123"):
                            pass
                    else:
                        error = repair.Q102DdRollbackUnsettled if outcome == "uncertain" else RuntimeError
                        with self.assertRaises(error):
                            with repair.repair_account_lease("123"):
                                raise error("LEASE_TEST")
                self.assertEqual(lease.release.call_count, int(outcome != "uncertain"))

    def test_expired_orphan_requires_exact_owner_and_no_reservation(self):
        old = {"schema": "disdex-account-lock/v1", "accountScope": "ASTER_FUTURES",
               "ownerId": "STABLE4_ASTER_CAPACITY:48911238861", "expiresAt": 1_000, "reservations": []}
        repair.validate_expired_repair_lease(old, 1_001)
        for value in ({**old, "ownerId": "STABLE4_ASTER_CAPACITY:48911238862"},
                      {**old, "reservations": [{"quantity": 1}]}, {**old, "expiresAt": 1_001}):
            with self.assertRaisesRegex(RuntimeError, "Q102_DD_ORPHAN_LEASE_INELIGIBLE"):
                repair.validate_expired_repair_lease(value, 1_001)


if __name__ == "__main__":
    unittest.main()
