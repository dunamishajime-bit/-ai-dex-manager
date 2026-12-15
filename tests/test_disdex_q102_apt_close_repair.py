import hashlib
import json
from pathlib import Path
import sys
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import Mock, patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts/ops/deploy"))
import disdex_q102_apt_close_repair as repair


class AptCloseRepair(unittest.TestCase):
    def witness(self):
        now = repair.PLAN["ownerCloseAt"] + 10_000
        old = {"runtimeCommitSha": repair.PLAN["q102SourceSha"], "strategyId": repair.SCOPE,
               "version": 1, "mode": "LIVE", "position": {"symbol": "APTUSDT", "side": -1, "quantity": 42},
               "failures": [{"message": "retained"}], "lastProcessedReferenceTs": now - 20_000}
        close = {"symbol": "APTUSDT", "clientOrderId": "fixture-close", "orderId": "5001", "fillId": "5002",
                 "side": "BUY", "quantity": 42, "price": 7, "atMs": repair.PLAN["ownerCloseAt"]}
        fill_hash = hashlib.sha256(b'["5002","5001"]').hexdigest()
        successor = {key: value for key, value in old.items() if key != "position"}
        successor.update(lastCompletedIdempotencyKey=fill_hash, lastReconciledAt=now, updatedAt=now,
                         lastProcessedReferenceTs=close["atMs"])
        return old, {"proof": close, "next": successor, "observedAt": now}, fill_hash, now

    def test_signed_close_preserves_failure_history_and_all_other_state(self):
        old, witness, digest, now = self.witness()
        with patch.dict(repair.PLAN, {"ownerCloseFillSha256": digest}):
            self.assertEqual(repair.successor_state(old, witness, now)[1], repair.exact_json(witness["next"]))
            witness["next"]["failures"] = []
            with self.assertRaisesRegex(RuntimeError, "SUCCESSOR_OUTSIDE_APPROVED_FIELDS"):
                repair.successor_state(old, witness, now)

    def test_ownership_binding_ignores_only_diagnostic_history(self):
        old, _, _, _ = self.witness()
        original = repair.owned_state_digest(old)
        self.assertEqual(original, repair.owned_state_digest({**old, "failures": [{"message": "new"}]}))
        self.assertNotEqual(original, repair.owned_state_digest({**old, "updatedAt": 123}))
        self.assertNotEqual(original, repair.owned_state_digest({**old, "position": {**old["position"], "quantity": 41}}))

    def test_wrong_or_stale_witness_is_rejected(self):
        old, witness, digest, now = self.witness()
        with patch.dict(repair.PLAN, {"ownerCloseFillSha256": digest}):
            with self.assertRaisesRegex(RuntimeError, "STATE_OR_WITNESS_CHANGED"):
                repair.successor_state(old, witness, now + 60_001)
            witness["proof"]["orderId"] = "5009"
            with self.assertRaisesRegex(RuntimeError, "SIGNED_FILL_CHANGED"):
                repair.successor_state(old, witness, now)

    def test_original_proofs_remain_in_the_same_baseline(self):
        previous = {"schema": "stable4-dd-owner-manual-close-set/v1", "proofs": [
            {"runner": "V4", "symbol": "AAVEUSDT", "baselineAt": 123},
            {"runner": "Q102", "symbol": "FETUSDT", "baselineAt": 123},
        ]}
        _, witness, _, _ = self.witness()
        after = json.loads(repair.append_proof(previous, 123, witness["proof"], "101"))
        self.assertEqual(after["proofs"][:2], previous["proofs"])
        self.assertEqual(after["proofs"][2]["runner"], "Q102")
        self.assertEqual(after["proofs"][2]["baselineAt"], 123)
        with self.assertRaisesRegex(RuntimeError, "PRIOR_CLOSE_PROOFS_CHANGED"):
            repair.append_proof(previous, 124, witness["proof"], "101")

    def test_dd_must_be_reconciled_before_q102_can_resume_and_rollback_is_scoped(self):
        for unhealthy in (False, True):
            with self.subTest(unhealthy=unhealthy), TemporaryDirectory() as folder:
                archive = Path(folder)
                operations = []
                original = {repair.Q102_STATE: b"old-q102", repair.PROOF: b"old-proof"}
                files = original.copy()
                old = {"liveEvidence": {"status": "UNRECONCILED", "baselineAt": 123}, "state": {}}
                new = {"liveEvidence": {"status": "RECONCILED", "baselineAt": 123}, "state": {}}

                def capture(path, *_):
                    path.mkdir()
                    return "snapshot"

                def replace(path, raw, _):
                    operations.append(("write", path))
                    files[path] = raw

                def read(path, _):
                    return {}, files[path] if path in files else json.dumps(new).encode()

                def accounting(_name, *, with_metadata=False):
                    if with_metadata:
                        return {}, json.dumps(old).encode()
                    return json.dumps(new).encode()

                def restore(*_):
                    operations.append(("rollback",))
                    files.update(original)

                def run(*command):
                    operations.append(command)
                    return "0" if command[1] == "show" else ""

                def observe(*_):
                    operations.append(("observe",))
                    if unhealthy:
                        raise RuntimeError("NO_HEALTHY_MARKS")
                    return (0, [1, 2, 3])

                with patch.multiple(repair, verify_boundary=Mock(), RECOVERY=archive,
                                    source_inputs=lambda: (({}, files[repair.Q102_STATE]), ({}, files[repair.PROOF])),
                                    prepare=Mock(return_value=(b"new-q102", b"new-proof")), writer_pid=Mock(return_value=1234),
                                    read_known_file=read, read_accounting_file=accounting, root_bytes=lambda path, _: files[path],
                                    capture_known_files=capture, restore_known_files=restore, fingerprints=Mock(),
                                    restore_one=replace, run=run, observe_writer=observe, validate_continuity=Mock()):
                    with patch.multiple(repair.gate, install_exact=Mock(),
                                        _safe_flat_get=Mock(return_value={"observedAt": repair.gate._now_ms()})):
                        if unhealthy:
                            with self.assertRaisesRegex(RuntimeError, "NO_HEALTHY_MARKS"):
                                repair.apply_repair(archive, Mock(), "101", Mock(), Mock(spec=["assert_held"]))
                            self.assertEqual(files, original)
                            self.assertNotIn(("write", repair.Q102_STATE), operations)
                            self.assertIn(("rollback",), operations)
                        else:
                            receipt = repair.apply_repair(archive, Mock(), "101", Mock(), Mock(spec=["assert_held"]))
                            self.assertEqual(receipt["status"], "Q102_APT_DD_RECONCILED")
                            self.assertEqual(files[repair.Q102_STATE], b"new-q102")
                            self.assertLess(operations.index(("observe",)), operations.index(("write", repair.Q102_STATE)))
                        self.assertEqual({operation[2] for operation in operations
                                          if operation[0] == "/usr/bin/systemctl"}, {repair.UNIT})
