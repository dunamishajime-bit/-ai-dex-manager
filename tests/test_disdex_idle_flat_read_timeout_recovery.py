import unittest
from pathlib import Path
import sys
from types import SimpleNamespace
from urllib.error import HTTPError
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts/ops/deploy"))
import disdex_idle_flat_read_timeout_recovery as repair
import disdex_idle_flat_read_timeout_recovery_action as transport


class IdleFlatReadRecoveryTest(unittest.TestCase):
    def test_transport_failure_does_not_echo_the_private_url_or_response(self):
        error = HTTPError("https://example.test/private", 503, "private response", {}, None)
        self.assertEqual(transport.safe_error(error), "IDLE_RECOVERY_HTTP_503")

    def setUp(self):
        self.state = {
            "schema": "disdex-idle-priority-state/v2", "runtimeSha": repair.RUNTIME,
            "positions": [], "pending": None, "manualReview": repair.REVIEW,
            "updatedAt": 12345, "lastAcceptedBySymbol": {"TESTUSDT": 100},
            "lastDecision": {"status": "example"}, "failures": [{"message": "original"}],
        }

    def test_clears_only_the_observed_read_timeout(self):
        self.assertEqual(repair.recoverable_state(self.state), {**self.state, "manualReview": None})
        self.assertEqual(self.state["manualReview"], repair.REVIEW)

    def test_expected_sigterm_failure_is_stopped_only_with_no_writer(self):
        self.assertTrue(repair.writer_quiesced({"activeState": "failed", "pid": 0}, "143", "0", []))
        self.assertTrue(repair.writer_quiesced({"activeState": "inactive", "pid": 0}, "0", "0", []))
        self.assertFalse(repair.writer_quiesced({"activeState": "failed", "pid": 56}, "143", "0", []))
        self.assertFalse(repair.writer_quiesced({"activeState": "failed", "pid": 0}, "143", "0", ["56"]))
        self.assertFalse(repair.writer_quiesced({"activeState": "failed", "pid": 0}, "2", "0", []))
        self.assertFalse(repair.writer_quiesced({"activeState": "activating", "pid": 0}, "143", "0", []))

    def test_unresolved_execution_or_any_owned_exposure_blocks_recovery(self):
        for change in ({"positions": [{}]}, {"pending": {}}, {"runtimeSha": "x" * 40},
                       {"manualReview": "IDLE_EXIT_UNKNOWN"}, {"manualReview": None}):
            with self.subTest(change=change):
                with self.assertRaisesRegex(ValueError, "IDLE_EXACT_FLAT_READ_TIMEOUT_REQUIRED"):
                    repair.recoverable_state({**self.state, **change})

    def test_fetch_review_recovery_requires_the_exact_incident(self):
        state = {**self.state, "runtimeSha": "ff2922f0fbd7857d861817bf24796e3a594e18cc",
                 "updatedAt": 1797183568513, "manualReview": "IDLE_RUNNER_FAIL_CLOSED:fetch failed"}
        plan = {"schema": "disdex-idle-flat-fetch-review-recovery/v1", "runtimeSha": state["runtimeSha"],
                "incidentAt": state["updatedAt"]}
        self.assertEqual(repair.recoverable_state(state, plan), {**state, "manualReview": None})
        for change in ({"updatedAt": state["updatedAt"] + 1}, {"pending": {"phase": "submitted"}},
                       {"manualReview": "IDLE_ENTRY_ERROR:fetch failed"}, {"positions": [{"quantity": 1}]}):
            with self.subTest(change=change):
                with self.assertRaises(ValueError):
                    repair.recoverable_state({**state, **change}, plan)

    def test_fetch_review_refuses_missing_or_nonempty_signed_history(self):
        with (patch.object(repair.gate, "_now_ms", return_value=repair.FETCH_INCIDENT_AT + 30_000),
              patch.object(repair.gate, "_validate_candidate_source"),
              patch.object(repair.subprocess, "run") as signed):
            signed.return_value = SimpleNamespace(returncode=0, stdout="IDLE_FETCH_REVIEW_SIGNED_HISTORY_FLAT\n")
            repair.verify_fetch_review_history()
            self.assertEqual(tuple(signed.call_args.args[0][-5:]), repair.FETCH_SYMBOLS)
            for receipt in (SimpleNamespace(returncode=1, stdout=""), SimpleNamespace(returncode=0, stdout="[]")):
                signed.return_value = receipt
                with self.assertRaisesRegex(ValueError, "IDLE_FETCH_REVIEW_HISTORY_UNVERIFIED"):
                    repair.verify_fetch_review_history()

    def test_current_incident_binds_both_runners_and_keeps_existing_protocol(self):
        incident = repair.CURRENT_FETCH_INCIDENT_AT
        idle, v4 = repair.FETCH_TARGETS[incident]
        plan = {"schema": repair.FETCH_SCHEMA, "runtimeSha": idle, "incidentAt": incident}
        current = {**self.state, "runtimeSha": idle, "updatedAt": incident, "manualReview": repair.FETCH_REVIEW}
        self.assertEqual(repair.recoverable_state(current, plan), {**current, "manualReview": None})
        with self.assertRaisesRegex(ValueError, "INCIDENCE_CHANGED"):
            repair.fetch_target({**plan, "runtimeSha": repair.FETCH_RUNTIME})
        with self.assertRaisesRegex(ValueError, "INCIDENCE_CHANGED"):
            repair.fetch_target({**plan, "incidentAt": incident + 1})
        with (patch.object(repair.gate, "_now_ms", return_value=incident + 30_000),
              patch.object(repair.gate, "_validate_candidate_source") as source,
              patch.object(repair.subprocess, "run") as signed):
            signed.return_value = SimpleNamespace(returncode=0, stdout="IDLE_FETCH_REVIEW_SIGNED_HISTORY_FLAT\n")
            repair.verify_fetch_review_history(plan)
            source.assert_called_once_with(v4)
            self.assertIn(str(incident - 300_000), signed.call_args.args[0])
