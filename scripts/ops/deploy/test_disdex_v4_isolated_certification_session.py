import json
import sys
import unittest
from pathlib import Path
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parent))
import disdex_v4_isolated_certification_session as session


class IsolatedCertificationSessionTests(unittest.TestCase):
    def test_reconciled_entry_requires_exact_archive_and_fresh_dd(self):
        current, target = session.RECONCILED_ENTRY_PAIR
        unit = f"disdex-v12-v4@{current}.service"
        props = {"ActiveState": "failed", "MainPID": "0", "Result": "exit-code", "ExecMainStatus": "2",
                 "WorkingDirectory": str(session.RELEASES / current)}
        with patch.object(session, "prop", side_effect=lambda _, key: props[key]):
            self.assertEqual(session.predecessor_state(unit, current, target), ("failed", "0"))
            with self.assertRaisesRegex(ValueError, "V4_ISOLATED_CURRENT_UNIT_MISMATCH"):
                session.predecessor_state(unit, current, "f" * 40)
        files = {
            "after-native.json": {"releaseSha": current, "revision": 5},
            "orders.json": {"releaseSha": current, "revision": 5},
            "pending-exposure.json": {"schema": "disdex-pending-exposure/v1", "entries": [{"status": "RELEASED"}]},
            "dd-ledger.json": {"state": {"updatedAt": 100_000}, "liveEvidence": {"status": "RECONCILED"}},
        }
        def root_file(path, *_args, **_kwargs):
            return json.dumps(files[path.name]).encode()
        with (patch.object(session, "root_dir"), patch.object(session, "root_file", side_effect=root_file),
              patch.object(session, "read_reconciled_entry_dd", side_effect=lambda *_: files["dd-ledger.json"]),
              patch.object(session.time, "time", return_value=101)):
            session.verify_reconciled_entry_predecessor(1000, 1000)
            files["dd-ledger.json"]["state"]["updatedAt"] = -500_000
            with self.assertRaisesRegex(ValueError, "V4_ISOLATED_ENTRY_DD_NOT_READY"):
                session.verify_reconciled_entry_predecessor(1000, 1000)
            files["pending-exposure.json"]["entries"][0]["status"] = "PENDING"
            with self.assertRaisesRegex(ValueError, "V4_ISOLATED_ENTRY_PENDING_RESERVATION"):
                session.verify_reconciled_entry_predecessor(1000, 1000)
            files["orders.json"]["revision"] = 6
            with self.assertRaisesRegex(ValueError, "V4_ISOLATED_ENTRY_RECONCILIATION_CHANGED"):
                session.verify_reconciled_entry_predecessor(1000, 1000)

    def test_peer_review_proof_requires_the_exact_stopped_runtime(self):
        current, target = session.STOPPED_PEER_REVIEW_PAIR
        unit = f"disdex-v12-v4@{current}.service"
        values = {"ActiveState": "failed", "MainPID": "0", "Result": "exit-code", "ExecMainStatus": "2",
                  "WorkingDirectory": str(session.RELEASES / current)}
        with patch.object(session, "prop", side_effect=lambda _, key: values[key]):
            self.assertEqual(session.predecessor_state(unit, current, target), ("failed", "0"))
            with self.assertRaisesRegex(ValueError, "V4_ISOLATED_CURRENT_UNIT_MISMATCH"):
                session.predecessor_state(unit, current, "a" * 40)
        files = {dest.name: digest for _, dest, digest in session.budget_overlays(session.RELEASES / target)}
        self.assertEqual(files["disdex-aster-global-rate-budget.ts"], session.RECOVERED_BUDGET_DIGEST)

    def test_stopped_budget_priority_recovery_keeps_the_issuer_read_only(self):
        current, target = session.STOPPED_BUDGET_PRIORITY_PAIR
        unit = f"disdex-v12-v4@{current}.service"
        values = {"ActiveState": "failed", "MainPID": "0", "Result": "exit-code", "ExecMainStatus": "2",
                  "WorkingDirectory": str(session.RELEASES / current)}
        with patch.object(session, "prop", side_effect=lambda _, key: values[key]):
            self.assertEqual(session.predecessor_state(unit, current, target), ("failed", "0"))
            with self.assertRaisesRegex(ValueError, "V4_ISOLATED_CURRENT_UNIT_MISMATCH"):
                session.predecessor_state(unit, current, "c" * 40)
            values["ExecMainStatus"] = "1"
            with self.assertRaisesRegex(ValueError, "V4_ISOLATED_CURRENT_UNIT_MISMATCH"):
                session.predecessor_state(unit, current, target)
        mounts = {dest.name: digest for _, dest, digest in session.budget_overlays(session.RELEASES / target)}
        self.assertEqual(mounts["disdex-aster-global-rate-budget.ts"], session.RECOVERED_BUDGET_DIGEST)
        _, _, raw = session.monitor_dropin(target)
        self.assertIn(b"V12_V4_OPERATION_MODE=MONITOR_ONLY", raw)
        self.assertIn(b"V12_V4_ORDERS_ENABLED=false", raw)
        self.assertNotIn(b"DISDEX_V4_BUDGET_BROKER_MODE=LIVE", raw)

    def test_unexpected_failure_reports_only_class_and_code_location(self):
        try:
            raise PermissionError('PRIVATE /secret/path token=value')
        except PermissionError as error:
            reason = session.safe_failure_reason(error)
        self.assertRegex(reason, r'^V4_ISOLATED_SESSION_FAILED_PERMISSIONERROR_L[0-9]+$')
        self.assertNotIn('PRIVATE', reason)
        self.assertNotIn('secret', reason)
        self.assertEqual(session.safe_failure_reason(ValueError('V4_ISOLATED_HOLD_CHANGED')),
                         'V4_ISOLATED_HOLD_CHANGED')

    def test_the_dropin_disables_trading_and_bounds_the_proof_session(self):
        sha = "a" * 40
        unit, root, raw = session.monitor_dropin(sha)
        text = raw.decode("ascii")
        self.assertEqual(unit, "disdex-v12-v4-monitor@" + sha + ".service")
        self.assertIn("V12_V4_ORDERS_ENABLED=false", text)
        self.assertIn("V12_V4_OPERATION_MODE=MONITOR_ONLY", text)
        self.assertIn("RuntimeMaxSec=9min", text)
        self.assertIn("Restart=no", text)
        self.assertIn(f"DISDEX_RUNNER_TICK_HEARTBEAT_ROOT={root.as_posix()}", text)
        self.assertIn("DISDEX_ASTER_SHARED_CLOSED_BARS=true", text)
        self.assertIn(f"DISDEX_ASTER_SHARED_CLOSED_BARS_DIR={root.as_posix()}/aster-confirmed-klines-v1", text)
        self.assertNotIn("/var/lib/disdex/shared/aster-confirmed-klines-v1", text)
        self.assertIn("ReadWritePaths=/var/lib/disdex/shared/aster-signer-nonces", text)
        self.assertNotIn("/var/lib/disdex/runner-health/ticks", text)
        self.assertIn("scripts/v12-v4-monitor-only-runner.ts --daemon", text)
        self.assertIn(f"/usr/bin/node --import /home/deploy/disdex-trading/releases/{sha}/node_modules/tsx/dist/loader.mjs", text)
        for module, source in session.BUDGET_OVERLAY.items():
            release = f"/home/deploy/disdex-trading/releases/{sha}"
            self.assertIn(f"{release}/deploy/v4-staged-overlay/files/lib/{module}.src:{release}/lib/{module}", text)
        self.assertFalse(any("/var/lib/disdex/shared " in line for line in text.splitlines()
                             if line.startswith("ReadWritePaths=")))

    def test_sandbox_start_checks_match_the_private_writable_directory(self):
        _, root, raw = session.monitor_dropin("a" * 40)
        lines = raw.decode("ascii").splitlines()
        checks = [line for line in lines if line.startswith("ExecStartPre=")]
        self.assertEqual(checks, [
            "ExecStartPre=",
            "ExecStartPre=/usr/bin/test -f /home/deploy/disdex-trading/releases/%i/.disdex-release-sha",
            "ExecStartPre=/usr/bin/grep -Fxq %i /home/deploy/disdex-trading/releases/%i/.disdex-release-sha",
            "ExecStartPre=/usr/bin/test -f /home/deploy/disdex-trading/releases/%i/node_modules/tsx/dist/cli.mjs",
            "ExecStartPre=/usr/bin/test ! -L /home/deploy/disdex-trading/releases/%i/node_modules/tsx",
            f"ExecStartPre=/usr/bin/test -w {root.as_posix()}",
        ])
        self.assertIn("StateDirectory=", lines)

    def test_retry_accepts_failed_quiescent_unit_without_allowing_overlap(self):
        unit = "probe.service"
        for state, pid, dropins, expected in [
            ("inactive", "0", "", True),
            ("failed", "0", "", True),
            ("failed", "1", "", False),
            ("activating", "0", "", False),
            ("inactive", "0", "/other.conf", False),
        ]:
            with self.subTest(state=state, pid=pid, dropins=dropins):
                props = dict(ActiveState=state, MainPID=pid, DropInPaths=dropins)
                with patch.object(session, "prop", side_effect=lambda _unit, key: props[key]):
                    self.assertEqual(session.is_quiescent(unit), expected)

    def test_cleanup_waits_past_systemd_stop_timeout_and_checks_both_pids(self):
        with patch.object(session, "ctl") as ctl, \
             patch.object(session, "prop", side_effect=lambda _unit, key:
                          "0" if key == "MainPID" else "failed"):
            session.stop_temporary_units("isolated.service", "proof-broker.service")
        ctl.assert_called_once_with("stop", "isolated.service", "proof-broker.service", timeout=90)

    def test_cleanup_refuses_to_remove_files_when_any_process_remains(self):
        with patch.object(session, "ctl"), patch.object(session, "prop", return_value="313"):
            with self.assertRaisesRegex(ValueError, "V4_ISOLATED_PROCESSES_STILL_ACTIVE"):
                session.stop_temporary_units("isolated.service", "proof-broker.service")

    def test_idle_stale_recovery_binds_pid_zero_exit_two_and_live_budget(self):
        current, target = session.STOPPED_IDLE_STALE_PAIR
        unit = f"disdex-v12-v4@{current}.service"
        props = {"ActiveState": "failed", "MainPID": "0", "Result":"exit-code", "ExecMainStatus":"2",
                 "WorkingDirectory": str(session.RELEASES / current)}
        with patch.object(session, "prop", side_effect=lambda _, key: props[key]):
            self.assertEqual(session.predecessor_state(unit, current, target), ("failed", "0"))
            with self.assertRaisesRegex(ValueError, "V4_ISOLATED_CURRENT_UNIT_MISMATCH"):
                session.predecessor_state(unit, current, "f" * 40)
            props["ExecMainStatus"] = "1"
            with self.assertRaisesRegex(ValueError, "V4_ISOLATED_CURRENT_UNIT_MISMATCH"):
                session.predecessor_state(unit, current, target)
        overlays = {source.name: digest for source, _, digest in session.budget_overlays(session.RELEASES / target)}
        self.assertEqual(overlays["disdex-aster-global-rate-budget.ts.src"], session.RECOVERED_BUDGET_DIGEST)

    def test_only_the_exact_budget_repair_accepts_a_failed_closed_predecessor(self):
        current = "63e4c01df16e127647a73c8f11e20a4729bfd39c"
        target = "5cfbf0fbc28879b6d53b8c3b51e5d8b8276bda0f"
        unit = f"disdex-v12-v4@{current}.service"
        values = {"ActiveState": "failed", "MainPID": "0", "Result": "exit-code", "ExecMainStatus": "2",
                  "WorkingDirectory": str(session.RELEASES / current)}
        with patch.object(session, "prop", side_effect=lambda _, key: values[key]):
            self.assertEqual(session.predecessor_state(unit, current, target), ("failed", "0"))
            with self.assertRaisesRegex(ValueError, "V4_ISOLATED_CURRENT_UNIT_MISMATCH"):
                session.predecessor_state(unit, current, "c" * 40)
            values["MainPID"] = "17"
            with self.assertRaisesRegex(ValueError, "V4_ISOLATED_CURRENT_UNIT_MISMATCH"):
                session.predecessor_state(unit, current, target)

    def test_stopped_margin_repair_is_exact_and_rejects_other_exit_codes(self):
        current = "4c0da1a0705660d43028fbeb7575b1e9564dae6f"
        target = "feb2a1de035ec3f504049398876c28ccef6136f4"
        unit = f"disdex-v12-v4@{current}.service"
        values = {"ActiveState": "failed", "MainPID": "0", "Result": "exit-code", "ExecMainStatus": "2",
                  "WorkingDirectory": str(session.RELEASES / current)}
        with patch.object(session, "prop", side_effect=lambda _, key: values[key]):
            self.assertEqual(session.predecessor_state(unit, current, target), ("failed", "0"))
            values["ExecMainStatus"] = "1"
            with self.assertRaisesRegex(ValueError, "V4_ISOLATED_CURRENT_UNIT_MISMATCH"):
                session.predecessor_state(unit, current, target)

    def test_stopped_q102_recovery_accepts_only_the_attested_predecessor(self):
        current = "c46ce929d783651357a63d60422bde49a42926a9"
        target = "c2ba5e184b37fb191dda508ca64a27b815f8dd49"
        unit = f"disdex-v12-v4@{current}.service"
        values = {"ActiveState": "failed", "MainPID": "0", "Result": "exit-code", "ExecMainStatus": "2",
                  "WorkingDirectory": str(session.RELEASES / current)}
        with patch.object(session, "prop", side_effect=lambda _, key: values[key]):
            self.assertEqual(session.predecessor_state(unit, current, target), ("failed", "0"))
            with self.assertRaisesRegex(ValueError, "V4_ISOLATED_CURRENT_UNIT_MISMATCH"):
                session.predecessor_state(unit, current, "c" * 40)
            for field, invalid in (("MainPID", "17"), ("ExecMainStatus", "1"), ("Result", "signal"),
                                   ("WorkingDirectory", str(session.RELEASES / target))):
                with self.subTest(field=field), patch.dict(values, {field: invalid}):
                    with self.assertRaisesRegex(ValueError, "V4_ISOLATED_CURRENT_UNIT_MISMATCH"):
                        session.predecessor_state(unit, current, target)

    def test_recovery_does_not_stop_an_unrecognized_unit(self):
        path = Path("candidate.service.d") / "90-aster-isolated-certificate.conf"
        with patch.object(session.Path, "exists", return_value=True), \
             patch.object(session.Path, "iterdir", return_value=iter([path, path.with_suffix(".unexpected")])), \
             patch.object(session, "root_dir"), patch.object(session, "stop_temporary_units") as stop:
            with self.assertRaisesRegex(ValueError, "V4_ISOLATED_UNRECOGNIZED_RESIDUE"):
                session.recover_temporary_session("isolated.service", "broker.service",
                                                  Path("sandbox"), path, b"reviewed", {}, 1000)
        stop.assert_not_called()

    def test_no_runtime_path_override_from_the_plan(self):
        for invalid in ["c"*39, "c"*40+"\n", "c"*39+"/", "C"*40]:
            with self.assertRaisesRegex(ValueError, "V4_ISOLATED_SHA_INVALID"):
                session.monitor_dropin(invalid)


if __name__ == "__main__":
    unittest.main()
