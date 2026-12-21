import copy
import hashlib
import io
import json
import os
import sys
import tempfile
import types
import unittest
from pathlib import Path
from unittest.mock import MagicMock, patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts/ops/deploy"))
if sys.platform == "win32":
    sys.modules.setdefault("fcntl", types.SimpleNamespace(LOCK_EX=2, LOCK_SH=1, LOCK_NB=4, LOCK_UN=8))
import disdex_h48_stop8_permit_commit as permit_commit
import disdex_h48_stop8_permit_preflight as preflight
import disdex_h48_stop8_permit_renewal as renewal
import disdex_owner_approval as owner_approval


class H48PermitRenewalTests(unittest.TestCase):
    def setUp(self):
        self.before = {"approvedSha": renewal.CAPACITY_HYPE, "scope": "HYPE_TREND_LONG",
                       "ordersEnabled": True, "certificateSha256": "b" * 64,
                       "issuedAt": 1000, "expiresAt": 9000}
        self.after = {**self.before, "issuedAt": 3000, "expiresAt": 12000}

    def run_root_with_deployment_contention(self, lock_results, clock):
        script = Path(renewal.__file__)
        root = script.parent / "root-test-fixture"
        entry = root / "h48-stop8-certificate-staging" / "42" / script.name
        argv = [str(entry), renewal.GUARD_HYPE, "a" * 64, "goal", "42", "{}"]
        stdin = types.SimpleNamespace(buffer=io.BytesIO(b"test fixture"))
        fake_time = types.SimpleNamespace(monotonic=MagicMock(side_effect=clock), sleep=MagicMock())
        fcntl = sys.modules["fcntl"]
        with (
            patch.object(renewal.boot, "OPS", root),
            patch.object(renewal.boot, "trusted"),
            patch.object(renewal.gate, "EXECUTION_LOCK", script),
            patch.object(os, "geteuid", return_value=0, create=True),
            patch.object(os, "O_NOFOLLOW", getattr(os, "O_NOFOLLOW", 0), create=True),
            patch.object(sys, "argv", argv),
            patch.object(sys, "stdin", stdin),
            patch.object(owner_approval, "time", fake_time),
            patch.object(fcntl, "flock", side_effect=lock_results, create=True) as flock,
            patch.object(permit_commit, "inspect_capacity_sources", side_effect=ValueError(
                "H48_RENEWAL_TEST_ENTERED_LOCKED_TRANSACTION")) as root_checks,
            self.assertRaises(SystemExit) as result,
        ):
            exec(compile(script.read_bytes(), str(script), "exec"), {"__name__": "__main__", "__file__": str(entry)})
        for call in flock.call_args_list:
            self.assertEqual(call.args[1], fcntl.LOCK_EX | fcntl.LOCK_NB)
        return result.exception.code, flock.call_count, root_checks.call_count, fake_time.sleep.call_count

    def test_root_retries_transient_deployment_lock_before_starting_transaction(self):
        result = self.run_root_with_deployment_contention(
            [BlockingIOError(11, "shared deployment lock held"), None], [100.0, 100.2])
        self.assertEqual(result, ("H48_RENEWAL_TEST_ENTERED_LOCKED_TRANSACTION", 2, 1, 1))

    def test_root_reports_lock_timeout_without_entering_transaction(self):
        result = self.run_root_with_deployment_contention(
            [BlockingIOError(11, "shared deployment lock held")] * 2, [100.0, 114.9, 115.1])
        self.assertEqual(result, ("DISDEX_DEPLOYMENT_LOCK_BUSY", 2, 0, 1))

    def test_guard_release_lease_binds_the_verified_v4_runtime(self):
        for v4 in (renewal.GUARD_V4, renewal.V4_BUDGET_PRIORITY_RECOVERY,
                   renewal.V4_PEER_REVIEW_RECOVERY, renewal.V4_API_WAIT_REDUCTION,
                   renewal.V4_IDLE_STALE_RECOVERY, renewal.V4_ENTRY_HOLD_RECOVERY,
                   renewal.V4_ENTRY_ROUNDTRIP_RECOVERY):
            with self.subTest(v4=v4), patch.object(renewal, "account_lease") as account:
                with renewal.renewal_lease("42", companion_v4=v4):
                    pass
                account.assert_called_once_with(v4, "42")
        with self.assertRaisesRegex(ValueError, "H48_RENEWAL_V4_LEASE_IDENTITY_INVALID"):
            with renewal.renewal_lease("42", companion_v4="f" * 40):
                pass

    def test_only_time_window_changes(self):
        renewal.validate_extension(self.before, self.after, 4000)
        for changed in ({"ordersEnabled": False}, {"certificateSha256": "c" * 64},
                        {"expiresAt": 8999}, {"expiresAt": 90_000_000}, {"issuedAt": 5000}):
            with self.subTest(changed=changed), self.assertRaises(ValueError):
                renewal.validate_extension(self.before, {**self.after, **changed}, 4000)
        with self.assertRaises(ValueError):
            renewal.validate_extension(self.before, self.after, 9000)

    def test_explicit_recertification_preserves_the_expired_permit_identity(self):
        before = {**self.before, "approvedSha": renewal.GUARD_HYPE}
        current = {**before, "issuedAt": 10_000, "expiresAt": 50_000_000}
        renewal.validate_extension(before, current, 10_001, recertify=True)
        with self.assertRaises(ValueError):
            renewal.validate_extension(before, current, 10_001)
        for edited in ({"certificateSha256": "c" * 64}, {"ordersEnabled": False}, {"approvedSha": "d" * 40},
                       {"expiresAt": 100_000}, {"issuedAt": 10_002}):
            with self.subTest(edited=edited), self.assertRaises(ValueError):
                renewal.validate_extension(before, {**current, **edited}, 10_001, recertify=True)
        with self.assertRaises(ValueError):
            renewal.validate_extension({**before, "expiresAt": 11_000}, current, 10_001, recertify=True)

    def test_recertification_requires_every_other_runner_permit_to_be_current(self):
        states = {"HYPE_TREND_LONG": {"OrderPermitCurrent": False}, "V12_V4": {"OrderPermitCurrent": True}}
        with patch.object(renewal.boot, "inspect_units", return_value=states):
            self.assertEqual(renewal.verify_precommit_units({}, recertify=True), states)
            states["V12_V4"]["OrderPermitCurrent"] = False
            with self.assertRaisesRegex(ValueError, "H48_RECERTIFY_PEER_AUTHORITY_NOT_CURRENT"):
                renewal.verify_precommit_units({}, recertify=True)

    def test_local_preflight_reads_large_v4_ledger_and_requires_confirmed_flat_state(self):
        source = renewal.GUARD_SUCCESSOR_HYPE
        v4 = renewal.V4_ENTRY_ROUNDTRIP_RECOVERY
        proof = {"sourceSha": v4}
        ledger = {"schema": 2, "releaseSha": v4, "state": {"legs": {"leg": {"qty": 0}}},
                  "intents": {"stop": {"stage": "TERMINAL"}}, "history": "x" * 5_057_018}
        read_runtime_file = preflight.read_known_file

        def read_test_file(path, deploy_uid):
            self.assertEqual(deploy_uid, 1000)
            return read_runtime_file(path, getattr(os, "getuid", lambda: 0)())

        with (tempfile.TemporaryDirectory() as directory,
              patch.object(preflight, "inspect_capacity_sources"),
              patch.object(preflight.boot, "load_plan", return_value={}),
              patch.object(preflight.boot, "verify_shared"),
              patch.object(preflight, "verify_precommit_units", return_value={}),
              patch.object(preflight, "require_running_renewal_pair"),
              patch.object(preflight, "verify_flat_state"),
              patch.object(preflight, "read_known_file", side_effect=read_test_file),
              patch.object(os, "O_NOFOLLOW", getattr(os, "O_NOFOLLOW", 0), create=True),
              patch.object(os, "O_NONBLOCK", getattr(os, "O_NONBLOCK", 0), create=True)):
            path = Path(directory).resolve() / "orders.json"
            with patch.object(preflight, "V4_LEDGER", path):
                with self.assertRaisesRegex(ValueError, "H48_RENEWAL_V4_LEDGER_UNVERIFIED"):
                    preflight.preflight_current_pair(source, proof, recertify=True)
                cases = (
                    (ledger, None),
                    ({**ledger, "releaseSha": "f" * 40}, "H48_RENEWAL_V4_LEDGER_UNVERIFIED"),
                    ({**ledger, "state": {"legs": {"leg": {"qty": 3.5}}}}, "H48_RENEWAL_V4_LOCAL_EXPOSURE_NOT_FLAT"),
                    ({**ledger, "intents": {"stop": {"stage": "ACKNOWLEDGED"}}}, "H48_RENEWAL_V4_LOCAL_EXPOSURE_NOT_FLAT"),
                )
                for document, error in cases:
                    path.write_text(json.dumps(document), encoding="utf-8")
                    path.chmod(0o400 if sys.platform == "win32" else 0o600)
                    try:
                        if error:
                            with self.assertRaisesRegex(ValueError, error):
                                preflight.preflight_current_pair(source, proof, recertify=True)
                        else:
                            with self.assertRaisesRegex(ValueError, "JSON_FILE_INVALID"):
                                renewal.gate.read_json(path)
                            receipt = preflight.preflight_current_pair(source, proof, recertify=True)
                            self.assertEqual(receipt["status"], "H48_RENEWAL_LOCAL_PREFLIGHT_PASS")
                            self.assertEqual(receipt["ordersSent"], 0)
                    finally:
                        path.chmod(0o600)

    def test_boot_rebind_changes_only_the_exact_permit_artifact(self):
        path = "/root/hype.order-enable.json"
        prior_digest = hashlib.sha256(b"old").hexdigest()
        next_digest = hashlib.sha256(b"new").hexdigest()
        boot = {"holdSha256": "a" * 64, "runners": [
            {"scope": "V12_V4", "sha": "a" * 40, "artifacts": []},
            {"scope": "HYPE_TREND_LONG", "sha": renewal.CAPACITY_HYPE, "artifacts": [[path, prior_digest]]},
        ]}
        expected = copy.deepcopy(boot)
        expected["runners"][1]["artifacts"][0][1] = next_digest
        self.assertEqual(renewal.rebind_boot(boot, path, prior_digest, next_digest), expected)
        self.assertEqual(boot["runners"][1]["artifacts"][0][1], prior_digest)
        with self.assertRaises(ValueError):
            renewal.rebind_boot(boot, path, next_digest, prior_digest)

    def test_rebind_uses_the_exact_requested_guard_hype_and_keeps_other_pins(self):
        old, new = "a" * 64, "b" * 64
        v4 = {"scope": "V12_V4", "sha": "c46ce929d783651357a63d60422bde49a42926a9", "artifacts": []}
        for source in (renewal.GUARD_HYPE, renewal.GUARD_SUCCESSOR_HYPE):
            with self.subTest(source=source):
                path = "/etc/disdex/stable4/h48-stop8/" + source + ".order-enable.json"
                document = {"runners": [v4, {"scope": "HYPE_TREND_LONG", "sha": source, "artifacts": [[path, old]]}]}
                result = renewal.rebind_boot(document, path, old, new, source=source)
                self.assertEqual(result["runners"], [v4, {**document["runners"][1], "artifacts": [[path, new]]}])
                self.assertEqual(document["runners"][1]["artifacts"], [[path, old]])
                with self.assertRaisesRegex(ValueError, "H48_RENEWAL_BOOT_SCOPE_INVALID"):
                    renewal.rebind_boot(document, path, old, new, source=renewal.CAPACITY_HYPE)

    def test_staged_v4_can_never_authorize_renewal_before_its_pin_is_active(self):
        source = "c5b94b99d83ceac8f64b37bddb6318f8008b50fe"
        current = renewal.GUARD_V4
        candidate = "c46ce929d783651357a63d60422bde49a42926a9"
        boot = {"runners": [{"scope": "V12_V4", "sha": current}, {"scope": "HYPE_TREND_LONG", "sha": source}]}
        active = {"MainPID": "42", "ActiveState": "active", "SubState": "running"}
        states = {"V12_V4": active, "HYPE_TREND_LONG": active}
        renewal.require_running_renewal_pair(boot, states, source, current)
        with self.assertRaisesRegex(ValueError, "H48_RENEWAL_RUNNING_PAIR_MISMATCH"):
            renewal.require_running_renewal_pair(boot, states, source, candidate)
        boot["runners"][0]["sha"] = candidate
        renewal.require_running_renewal_pair(boot, states, source, candidate)
        with self.assertRaisesRegex(ValueError, "H48_RENEWAL_RUNNING_PAIR_MISMATCH"):
            renewal.require_running_renewal_pair(boot, {**states, "V12_V4": {**active, "MainPID": "0"}}, source, candidate)

    def test_releases_lease_after_success_and_settled_failure(self):
        for error in (None, ValueError("preflight"), renewal.RenewalUnsettled("rollback unknown")):
            with self.subTest(error=error), patch.object(renewal, "account_lease") as open_lease:
                lease = MagicMock()
                open_lease.return_value.__enter__.return_value = lease
                try:
                    with renewal.renewal_lease("87"):
                        if error is not None:
                            raise error
                except BaseException as observed:
                    self.assertIs(observed, error)
                if isinstance(error, renewal.RenewalUnsettled):
                    lease.release.assert_not_called()
                else:
                    lease.release.assert_called_once_with()

    def test_recovers_only_exact_expired_empty_orphan(self):
        lock = {"schema": "disdex-account-lock/v1", "accountScope": "ASTER_FUTURES",
                "ownerId": "STABLE4_ASTER_CAPACITY:" + renewal.ORPHAN_RUN,
                "reservations": [], "expiresAt": 1234}
        raw = json.dumps(lock).encode()
        with patch.object(renewal, "ORPHAN_DIGEST", hashlib.sha256(raw).hexdigest()):
            renewal.verify_orphan_lock(raw, 1235)
            with self.assertRaises(ValueError):
                renewal.verify_orphan_lock(raw, 1233)
            for field in ({"reservations": ["pending"]}, {"ownerId": "V12_V4_RUNNER"}):
                with self.assertRaises(ValueError):
                    renewal.verify_orphan_lock(json.dumps({**lock, **field}).encode(), 1235)


if __name__ == "__main__":
    unittest.main()
