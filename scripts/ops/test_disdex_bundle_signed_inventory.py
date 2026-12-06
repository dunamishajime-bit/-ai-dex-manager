from pathlib import Path
from types import SimpleNamespace
from unittest import TestCase, mock
import json
import stat

from scripts.ops.deploy import disdex_runner_scoped_order_enable as gate


class SignedInventoryTests(TestCase):
    def test_live_tick_must_belong_to_new_generation_with_no_order_permission(self):
        sha = gate.BUNDLE_SOURCE_SHA
        unit = f"disdex-pengu-dual-ls-v2@{sha}.service"
        state = {"runner": "PENGU_V8", "sourceSha": sha, "unit": unit, "liveStartRequestedAt": 1000}
        value = {"schema": "disdex-runner-tick/v1", "runnerId": "PENGU_V8", "runtimeSha": sha,
                 "expectedSha": sha, "serviceUnit": unit, "workingDirectory": str(gate.RELEASE_ROOT / sha),
                 "mainPid": 44, "tickStartedAt": 1001, "tickCompletedAt": 1020,
                 "status": "no-signal", "newOrdersAllowed": False}
        self.assertEqual(gate._validate_bundle_live_tick(value,state,1050),
                         {"lastTickAt":1020,"tickPid":44,"status":"no-signal"})
        for delta in ({"tickStartedAt":999}, {"tickStartedAt":None}, {"status":"locked"}):
            self.assertIsNone(gate._validate_bundle_live_tick({**value,**delta},state,1050))
        for delta in ({"schema":"disdex-runner-heartbeat/v1"}, {"mainPid":0}, {"tickCompletedAt":1100},
                      {"newOrdersAllowed":True}, {"ordersSent":1}, {"runtimeSha":"f"*40}):
            with self.subTest(delta=delta),self.assertRaisesRegex(ValueError,"BUNDLE_LIVE_TICK_"):
                gate._validate_bundle_live_tick({**value,**delta},state,1050)

    def test_bundle_readiness_checks_v4_evidence_before_any_approval_redemption(self):
        with mock.patch.object(gate.os, "geteuid", return_value=0, create=True), \
             mock.patch.object(gate, "_read_hold_for_source"), \
             mock.patch.object(gate, "_validate_shared_safety"), \
             mock.patch.object(gate, "_wait_for_live_dd_observer"), \
             mock.patch.object(gate, "_safe_flat_get"), \
             mock.patch.object(gate, "_validate_candidate_source_for_readiness", return_value=False), \
             mock.patch.object(gate, "_validate_v4_live_evidence", side_effect=ValueError(
                 "V4_TIME37_APPROVAL_SHA_MISSING_OR_MISMATCH"
             )) as verify, \
             mock.patch.object(gate, "_validate_service_before", side_effect=ValueError("FIXTURE_NO_SYSTEMD")), \
             mock.patch.object(gate, "_bundle_authorize") as authorize:
            result = gate._bundle_readiness_preflight()
        verify.assert_called_once_with(gate.RELEASE_ROOT / gate.BUNDLE_SOURCE_SHA, gate.BUNDLE_SOURCE_SHA,
                                       bundle=True, readiness_only=True)
        authorize.assert_not_called()
        self.assertEqual(result["status"], "RUNNER_READINESS_PREFLIGHT_BLOCKED")
        self.assertIn("V12_V4", result["blockedRunners"])
        self.assertEqual((result["ordersSent"], result["cancelsSent"], result["positionChangesSent"]), (0, 0, 0))

    def test_v4_eligibility_checks_pinned_release_as_runner_user_without_venue_credentials(self):
        trusted_tsx = Path("/trusted/node_modules/tsx/dist/cli.mjs")
        release = Path("/releases") / gate.BUNDLE_SOURCE_SHA
        with mock.patch.object(gate, "_validate_tsx_runtime_for_release", return_value=trusted_tsx), \
             mock.patch.object(gate.subprocess, "run", return_value=SimpleNamespace(
                 returncode=0, stdout="V4_LIVE_EVIDENCE_VALID\n", stderr=""
             )) as run:
            gate._validate_v4_live_evidence(release, gate.BUNDLE_SOURCE_SHA)
        command = run.call_args.args[0]
        self.assertEqual(command[:6], ["/usr/sbin/runuser", "-u", "deploy", "--", "/usr/bin/node", str(trusted_tsx)])
        self.assertIn("readV4TimeStopApproval", command[-1])
        self.assertIn("readV4ProductionCertificate", command[-1])
        self.assertEqual(run.call_args.kwargs["cwd"], str(release))
        self.assertEqual(run.call_args.kwargs["env"]["DISDEX_EXPECTED_V4_SHA"], gate.BUNDLE_SOURCE_SHA)
        self.assertEqual(set(run.call_args.kwargs["env"]), {"PATH", "DISDEX_EXPECTED_V4_SHA"})

    def test_v4_eligibility_fails_closed_and_only_surfaces_bounded_diagnostics(self):
        release = Path("/releases") / gate.BUNDLE_SOURCE_SHA
        for failure, reason in (
            (SimpleNamespace(returncode=1, stdout="", stderr="V4_TIME37_APPROVAL_SHA_MISSING_OR_MISMATCH\n"),
             "V4_TIME37_APPROVAL_SHA_MISSING_OR_MISMATCH"),
            (SimpleNamespace(returncode=1, stdout="", stderr="untrusted error\nV4_ROOT_CERTIFICATE_INVALID\n"),
             "V4_ROOT_CERTIFICATE_INVALID"),
            (SimpleNamespace(returncode=0, stdout="", stderr=""), "V4_LIVE_EVIDENCE_PROBE_FAILED"),
            (SimpleNamespace(returncode=1, stdout="", stderr="V4_secret text"), "V4_LIVE_EVIDENCE_PROBE_FAILED"),
        ):
            with self.subTest(reason=reason), \
                 mock.patch.object(gate, "_validate_tsx_runtime_for_release", return_value=Path("/tsx")), \
                 mock.patch.object(gate.subprocess, "run", return_value=failure), \
                 self.assertRaisesRegex(ValueError, f"^{reason}$"):
                gate._validate_v4_live_evidence(release, gate.BUNDLE_SOURCE_SHA)

    def test_idle_lineage_preserves_cooldown_and_failure_history_and_rejects_owned_exposure(self):
        record={"schema":"disdex-idle-priority-state/v2","runtimeSha":gate.IDLE_PREVIOUS_RUNTIME_SHA,
                "updatedAt":10,"positions":[],"pending":None,"manualReview":None,
                "lastAcceptedBySymbol":{"TAOUSDT":9},"failures":[{"message":"prior","occurredAt":9}]}
        gate._validate_idle_flat_lineage(record,gate.IDLE_PREVIOUS_RUNTIME_SHA)
        for field,value in [("positions",[{}]),("pending",{}),("manualReview","HOLD"),
                            ("runtimeSha","f"*40),("lastAcceptedBySymbol",None)]:
            with self.subTest(field=field),self.assertRaisesRegex(ValueError,"IDLE_STATE_LINEAGE"):
                gate._validate_idle_flat_lineage({**record,field:value},gate.IDLE_PREVIOUS_RUNTIME_SHA)
        updated={**record,"runtimeSha":gate.BUNDLE_SOURCE_SHA,"updatedAt":11}
        gate._validate_idle_lineage_readback(record,updated,gate.BUNDLE_SOURCE_SHA)
        with self.assertRaisesRegex(ValueError,"IDLE_STATE_LINEAGE_HISTORY_CHANGED"):
            gate._validate_idle_lineage_readback(record,{**updated,"lastAcceptedBySymbol":{}},gate.BUNDLE_SOURCE_SHA)

    def test_idle_readiness_accepts_audited_production_lineage_only(self):
        current = "2609d22c25e20ea048eb6eca5be477c88597ff9c"
        record = {"schema": "disdex-idle-priority-state/v2", "runtimeSha": current,
                  "updatedAt": 10, "positions": [], "pending": None, "manualReview": None,
                  "lastAcceptedBySymbol": {"TAOUSDT": 9}, "failures": []}
        state_path = mock.Mock()
        state_path.exists.return_value = True
        state_path.lstat.return_value = SimpleNamespace(st_mode=stat.S_IFREG | 0o600, st_uid=1000, st_size=100)
        with mock.patch.object(gate, "IDLE_LIVE_STATE_PATH", state_path), \
             mock.patch.object(gate, "read_json", return_value=(record, b"state")):
            self.assertEqual(gate._read_idle_flat_lineage(gate.BUNDLE_SOURCE_SHA), (record, b"state"))
            record["runtimeSha"] = "f" * 40
            with self.assertRaisesRegex(ValueError, "IDLE_STATE_LINEAGE_IDENTITY_INVALID"):
                gate._read_idle_flat_lineage(gate.BUNDLE_SOURCE_SHA)
            record["runtimeSha"] = current
            record["positions"] = [{}]
            with self.assertRaisesRegex(ValueError, "IDLE_STATE_LINEAGE_NOT_FLAT"):
                gate._read_idle_flat_lineage(gate.BUNDLE_SOURCE_SHA)

    def test_flat_residual_uses_its_own_schema_and_preserves_history(self):
        record = {"schema": "disdex-idle-residual-long-state/v1", "runtimeSha": gate.IDLE_PREVIOUS_RUNTIME_SHA,
                  "updatedAt":10,"position":None,"pending":None,"manualReview":None,"failures":[],
                  "lastDecision":{"reason":"NO_IDLE_RESIDUAL_LONG_SIGNAL"}}
        gate._validate_idle_flat_lineage(record, gate.IDLE_PREVIOUS_RUNTIME_SHA, residual=True)
        for change in ({"position":{}},{"positions":[{}]},{"pending":{}},{"manualReview":"HOLD"}):
            with self.assertRaisesRegex(ValueError,"IDLE_STATE_LINEAGE_NOT_FLAT"):
                gate._validate_idle_flat_lineage({**record,**change}, gate.IDLE_PREVIOUS_RUNTIME_SHA, residual=True)
        after = {**record,"runtimeSha":gate.BUNDLE_SOURCE_SHA,"updatedAt":11}
        gate._validate_idle_lineage_readback(record,after,gate.BUNDLE_SOURCE_SHA,residual=True)
        with self.assertRaisesRegex(ValueError,"IDLE_STATE_LINEAGE_HISTORY_CHANGED"):
            gate._validate_idle_lineage_readback(record,{**after,"lastDecision":None},gate.BUNDLE_SOURCE_SHA,residual=True)

    def test_activation_waits_for_the_real_dd_writer_without_accepting_unreconciled_mark(self):
        with mock.patch.object(gate,"_validate_live_dd_observer",side_effect=[
            ValueError("LIVE_DD_LEDGER_NOT_RECONCILED"),
            ValueError("LIVE_DD_LEDGER_NOT_RECONCILED"),
            None,
        ]) as verify, mock.patch.object(gate.time,"sleep") as wait:
            gate._wait_for_live_dd_observer(gate.BUNDLE_SOURCE_SHA)
            self.assertEqual(verify.call_count,3)
            self.assertEqual(wait.call_count,2)

    def test_dd_wait_never_masks_wrong_source_or_lack_of_reconciliation(self):
        for reason,attempts in [("LIVE_DD_WRITER_RUNTIME_MISMATCH",1),("LIVE_DD_LEDGER_NOT_RECONCILED",16)]:
            with self.subTest(reason=reason), \
                 mock.patch.object(gate,"_validate_live_dd_observer",side_effect=ValueError(reason)) as verify, \
                 mock.patch.object(gate.time,"sleep"):
                with self.assertRaisesRegex(ValueError,reason):
                    gate._wait_for_live_dd_observer(gate.BUNDLE_SOURCE_SHA)
                self.assertEqual(verify.call_count,attempts)

    def test_local_budget_rejection_is_retried_without_replaying_venue_errors(self):
        pending = SimpleNamespace(returncode=1, stderr=json.dumps({
            "status":"ASTER_READONLY_ACCOUNT_DIAGNOSTIC_FAIL_CLOSED",
            "message":"ASTER_GLOBAL_RATE_BUDGET_SATURATED:1800",
        }))
        ok = SimpleNamespace(returncode=0, stdout=json.dumps({
            "status":"ASTER_READONLY_ACCOUNT_DIAGNOSTIC_PASS","observedAt":10_000,
            "positions":[],"openOrders":[],"ordersSent":0,"cancelsSent":0,"positionChangesSent":0,
        }))
        with mock.patch.object(gate,"wait_for_aster_rate_budget_quiet") as quiet, \
             mock.patch.object(gate,"read_json",return_value=({"cooldownUntil":None},b"")), \
             mock.patch.object(gate,"_now_ms",return_value=10_001), \
             mock.patch.object(gate.time,"sleep") as delay, \
             mock.patch.object(gate.subprocess,"run",side_effect=[pending,ok]) as run:
            self.assertEqual(gate._safe_flat_get(Path("/release")),
                             {"observedAt":10_000,"positions":0,"orders":0})
            self.assertEqual(run.call_count,2)
            self.assertEqual(quiet.call_count,2)
            delay.assert_called_once_with(1.8)

    def test_hard_venue_errors_and_active_cooldown_fail_closed_without_retry(self):
        for message,cooldown,expected in [
            ("HTTP 429",None,"ASTER_SIGNED_GET_FAILED"),
            ("ASTER_GLOBAL_RATE_BUDGET_SATURATED:1800",20_000,"ASTER_SIGNED_GET_COOLDOWN"),
        ]:
            with self.subTest(message=message), mock.patch.object(gate,"wait_for_aster_rate_budget_quiet"), \
                 mock.patch.object(gate,"read_json",return_value=({"cooldownUntil":cooldown},b"")), \
                 mock.patch.object(gate,"_now_ms",return_value=10_001), \
                 mock.patch.object(gate.subprocess,"run",return_value=SimpleNamespace(returncode=1,stderr=json.dumps({
                     "status":"ASTER_READONLY_ACCOUNT_DIAGNOSTIC_FAIL_CLOSED","message":message,
                 }))) as run:
                with self.assertRaisesRegex(ValueError,expected):
                    gate._safe_flat_get(Path("/release"))
                self.assertEqual(run.call_count,1)

    def test_all_runner_checks_share_one_fresh_flat_account_observation_per_stage(self):
        flat={"observedAt":10_000,"positions":0,"orders":0}
        def row(**args):
            return {"runner":args["runner"],"holdRaw":b"hold"}
        with mock.patch.object(gate.os,"geteuid",return_value=0,create=True), \
             mock.patch.object(gate,"_bundle_authorize",return_value=({},{})), \
             mock.patch.object(gate,"_validate_live_dd_observer"), \
             mock.patch.object(gate,"_bundle_preflight_runner",side_effect=row) as runners, \
             mock.patch.object(gate,"_safe_flat_get",return_value=flat) as venue:
            _, states=gate._bundle_preflight(approval_id="a",run_id="r",token="t",permit_module_path=Path("p"))
            self.assertEqual(runners.call_count,6)
            venue.assert_called_once_with(gate.RELEASE_ROOT/gate.BUNDLE_SOURCE_SHA)
            self.assertTrue(all(s["venue"]==flat for s in states))

    def test_idle_issuer_readiness_and_authenticated_group_normalization_verify_exact_bytes(self):
        release=gate.RELEASE_ROOT/gate.BUNDLE_SOURCE_SHA
        raw=b"exact issuer"
        meta=SimpleNamespace(st_mode=stat.S_IFREG|0o444,st_uid=0,st_gid=1000)
        expected=gate.sha256(raw)
        with mock.patch.object(gate,"BUNDLE_IDLE_ISSUER_SHA256",expected), \
             mock.patch.object(Path,"lstat",return_value=meta), \
             mock.patch.object(Path,"read_bytes",return_value=raw) as read, \
             mock.patch.object(gate,"root_immutable") as strict, \
             mock.patch.object(gate.os,"chown",create=True) as chown:
            self.assertTrue(gate._verify_bundle_idle_issuer(release))
            chown.assert_not_called()
            self.assertTrue(gate._verify_bundle_idle_issuer(release,normalize=True))
            chown.assert_called_once_with(release/gate.BUNDLE_IDLE_ISSUER,0,0,follow_symlinks=False)
            strict.assert_called_once_with(release/gate.BUNDLE_IDLE_ISSUER)
            read.return_value=b"other issuer"
            chown.reset_mock()
            with self.assertRaisesRegex(ValueError,"IDLE_BUNDLE_ISSUER_SOURCE_MISMATCH"):
                gate._verify_bundle_idle_issuer(release,normalize=True)
            chown.assert_not_called()
