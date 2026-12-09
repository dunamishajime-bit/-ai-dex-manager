import json
from pathlib import PurePosixPath
import sys
import types
import unittest
from unittest.mock import patch

if sys.platform == "win32":
    sys.modules.setdefault("fcntl", types.SimpleNamespace(LOCK_EX=2, LOCK_SH=1, LOCK_NB=4, LOCK_UN=8))

import disdex_aster_capacity_lineage as lineage
import disdex_q102_guard_cutover as cutover

gate = lineage.gate
SOURCE = gate.P91_GUARD_RUNTIME
PROOF = "a" * 64


class PenguP91ScopedLineageTest(unittest.TestCase):
    def test_state_proof_preserves_the_native_risk_overlay(self):
        previous = gate.CAPACITY_V52_SOURCE_SHA
        metadata = {"uid": 1000, "gid": 1000, "mode": 0o600}
        overlay = {"generation": 1, "evidence": ["unchanged"]}
        state = {"runtimeCommitSha": previous, "mode": "LIVE", "version": 2,
                 "strategyId": "PENGU_DUAL_LS_V2_FINAL", "riskOverlay": overlay}
        expected = json.dumps(state).encode()
        with patch.object(lineage, "read_known_file", return_value=(metadata, expected)):
            observed, raw = lineage.read_flat_pengu(previous)
        self.assertEqual(raw, expected)
        self.assertEqual(observed["riskOverlay"], overlay)
        for extra in ({"pending": {"clientOrderId": "test"}}, {"position": {"quantity": 1}},
                      {"riskOverlay": {}}, {"runtimeCommitSha": SOURCE}):
            with patch.object(lineage, "read_known_file",
                              return_value=(metadata, json.dumps({**state, **extra}).encode())):
                with self.assertRaisesRegex(ValueError, "CAPACITY_PENGU_PREDECESSOR_NOT_FLAT"):
                    lineage.read_flat_pengu(previous)

    def test_exact_p91_runner_uses_real_certificate_verifier_and_correct_policy(self):
        arguments = {"runner": "PENGU_V8", "source_sha": SOURCE,
                     "unit": f"disdex-pengu-dual-ls-v2@{SOURCE}.service", "canonical_margin_guard": True}
        with patch.object(gate, "RELEASE_ROOT", PurePosixPath(gate.RELEASE_ROOT.as_posix())):
            env, command = gate._live_runtime_contract(**arguments)
        self.assertIn("Environment=DISDEX_STABLE4_PENGU_ENTRY_POLICY=P91", env)
        self.assertIn("DISDEX_STABLE4_PENGU_ENTRY_POLICY=P91", command)
        self.assertIn("PENGU_DUAL_LS_V2_MAX_GROSS=1.0", command)
        with (
            patch.object(lineage, "immutable_bytes") as immutable,
            patch.object(gate, "_validate_tsx_runtime_for_release", return_value="pinned-tsx") as launcher,
            patch.object(lineage.subprocess, "run",
                         return_value=types.SimpleNamespace(returncode=0, stdout=b"P91_EVIDENCE_PASS\n")) as run,
        ):
            lineage.verify_pengu_p91_protection(SOURCE, PROOF)
        self.assertEqual(immutable.call_args.kwargs["release_digest"], lineage.P91_PROTECTION_MODULE_SHA)
        self.assertIs(launcher.call_args.kwargs["allow_bundle_gid_normalization"], True)
        self.assertIn("readPenguP91ExitEvidence", run.call_args.args[0][2])
        self.assertEqual(run.call_args.args[0][3:], [SOURCE, PROOF])
        self.assertFalse(any("daemon" in arg for arg in run.call_args.args[0]))

    def test_p91_preflight_provisions_only_the_expected_namespace(self):
        scope = cutover.PENGU_SCOPE
        root = cutover.unit_plan.MONITOR_ROOT / SOURCE
        inputs = {"releases": {"peers": {"sha": SOURCE}}}
        self.assertEqual(cutover.unit_plan.runtime_namespace_directories(inputs), {root / "pengu"})
        with self.assertRaisesRegex(ValueError, "CAPACITY_NAMESPACE_SOURCE_NOT_APPROVED"):
            cutover.unit_plan.runtime_namespace_directories({"releases": {"peers": {"sha": "f" * 40}}})
        candidate = {"units": {}, "targets": {}, "preserved": {}, "artifacts": {},
                     "markerPath": cutover.Path(__file__).with_suffix(".absent")}
        with (
            patch.object(cutover, "compile_scope", return_value=candidate),
            patch.object(gate, "_validate_candidate_source_for_readiness"),
            patch.object(cutover.unit_plan, "prepare_runtime_namespace_directories") as prepare,
            patch.object(cutover.unit_plan, "verify_namespace_sources") as verify,
            patch.object(lineage, "read_flat_pengu"),
            patch.object(lineage, "verify_pengu_p91_protection"),
            patch.object(gate, "_validate_shared_safety"),
            patch.object(gate, "_wait_for_live_dd_observer"),
            patch.object(gate, "_safe_flat_get", return_value={"positions": 0, "orders": 0}),
        ):
            self.assertEqual(cutover.immutable_stage_for_q102({"scope": scope, "sourceSha": SOURCE}, PROOF)["scope"],
                             scope)
        prepare.assert_called_once_with(inputs)
        verify.assert_called_once_with({}, {}, {}, planned_files={}, planned_dirs={root / "pengu"})

    def test_p91_uses_scoped_migration_and_live_v4_lease(self):
        scope = cutover.PENGU_SCOPE
        row = {"scope": scope, "unit": "disdex-pengu@old.service", "artifacts": []}
        previous = {"runners": [row]}
        config = {"before": previous, "after": previous, "states": {},
                  "markerPath": PurePosixPath("/unused/pengu.active.json")}
        lease = unittest.mock.MagicMock()
        def enter_swap(_cohort, hold, **commands):
            self.assertIn("verify_cycles", commands)
            self.assertIn("rollback_allowed", commands)
            with hold():
                return {"scope": scope}
        with (
            patch.object(cutover.Path, "mkdir"),
            patch.object(gate, "trusted_dir"),
            patch.object(cutover, "compile_scope", return_value=config),
            patch.object(cutover, "RunnerCohort") as cohort,
            patch.object(cutover, "account_lease", return_value=lease) as account,
            patch.object(cutover, "switch_runner_cohort", side_effect=enter_swap),
        ):
            self.assertEqual(cutover.execute({"scope": scope, "sourceSha": SOURCE}, PROOF, "123",
                                             {"nonce": "fixture"}, None, -1), {"scope": scope})
        account.assert_called_once_with(cutover.V4, "123")
        self.assertEqual(cohort.call_args.kwargs["scopes"], [scope])

    def test_unverified_certificate_fails_closed(self):
        with (
            patch.object(lineage, "immutable_bytes"),
            patch.object(gate, "_validate_tsx_runtime_for_release", return_value="pinned-tsx") as launcher,
            patch.object(lineage.subprocess, "run", return_value=types.SimpleNamespace(returncode=1, stdout=b"")),
        ):
            with self.assertRaisesRegex(ValueError, "CAPACITY_P91_NATIVE_PROTECTION_UNVERIFIED"):
                lineage.verify_pengu_p91_protection(SOURCE, PROOF)


if __name__ == "__main__":
    unittest.main()
