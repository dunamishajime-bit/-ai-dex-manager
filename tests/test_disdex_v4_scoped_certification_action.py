import importlib.util
import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch


ROOT = Path(__file__).resolve().parents[1]
SPEC = importlib.util.spec_from_file_location("v4_action", ROOT / "scripts/ops/deploy/disdex_v4_scoped_certification_action.py")
MOD = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(MOD)
SCHEDULE_SPEC = importlib.util.spec_from_file_location("v4_schedule", ROOT / "scripts/ops/deploy/disdex_v4_scoped_refresh_schedule.py")
SCHEDULE = importlib.util.module_from_spec(SCHEDULE_SPEC)
SCHEDULE_SPEC.loader.exec_module(SCHEDULE)
RUNTIME = "a" * 40
CONTROL = "b" * 40
GOAL = "8f987580-4c83-4838-b18f-92c4c2f256bf"


class ScopedCertificationWorkflowTests(unittest.TestCase):
    def test_peer_review_checkout_and_execution_verify_the_same_pinned_issuer(self):
        workflow = (ROOT / ".github/workflows/disdex-stable4-v4-scoped-certification.yml").read_text()
        self.assertIn(f"V4_PEER_REVIEW_ISSUER_SHA: {MOD.PEER_REVIEW_ISSUER_SHA}", workflow)
        self.assertIn(f"V4_PEER_REVIEW_ISSUANCE_PLAN_SHA: {MOD.PEER_REVIEW_ISSUANCE_CONTROL}", workflow)
        self.assertEqual(MOD.issuer_identity("isolated-prepare", MOD.PEER_REVIEW_ISSUANCE_CONTROL,
                                            MOD.PEER_REVIEW_RUNTIME),
                         (MOD.PEER_REVIEW_ISSUER_CI, MOD.PEER_REVIEW_ISSUER_SHA))
        self.assertEqual(MOD.issuer_identity("isolated-prepare", CONTROL, RUNTIME),
                         (MOD.ISOLATED_ISSUER_CI, MOD.ISOLATED_ISSUER_SHA))
        for control, runtime in ((CONTROL, MOD.PEER_REVIEW_RUNTIME), (MOD.PEER_REVIEW_ISSUANCE_CONTROL, RUNTIME)):
            with self.subTest(control=control, runtime=runtime):
                with self.assertRaisesRegex(ValueError, "V4_PEER_REVIEW_ISSUANCE_IDENTITY_MISMATCH"):
                    MOD.issuer_identity("isolated-prepare", control, runtime)

    def test_api_wait_issuance_uses_the_existing_trusted_issuer_for_the_exact_pair(self):
        workflow = (ROOT / ".github/workflows/disdex-stable4-v4-scoped-certification.yml").read_text()
        self.assertIn(f"V4_API_WAIT_ISSUANCE_PLAN_SHA: {MOD.API_WAIT_ISSUANCE_CONTROL}", workflow)
        self.assertEqual(MOD.issuer_identity("isolated-prepare", MOD.API_WAIT_ISSUANCE_CONTROL,
                                            MOD.API_WAIT_RUNTIME),
                         (MOD.PEER_REVIEW_ISSUER_CI, MOD.PEER_REVIEW_ISSUER_SHA))
        for control, runtime in ((CONTROL, MOD.API_WAIT_RUNTIME), (MOD.API_WAIT_ISSUANCE_CONTROL, RUNTIME)):
            with self.assertRaisesRegex(ValueError, "V4_API_WAIT_ISSUANCE_IDENTITY_MISMATCH"):
                MOD.issuer_identity("isolated-prepare", control, runtime)

    def test_idle_stale_recovery_rejects_mixed_candidate_and_runtime(self):
        workflow = (ROOT / ".github/workflows/disdex-stable4-v4-scoped-certification.yml").read_text()
        self.assertIn(f"V4_IDLE_STALE_ISSUANCE_PLAN_SHA: {MOD.IDLE_STALE_ISSUANCE_CONTROL}", workflow)
        self.assertIn(f"V4_IDLE_STALE_ISSUER_SHA: {MOD.IDLE_STALE_ISSUER_SHA}", workflow)
        self.assertEqual(MOD.issuer_identity("isolated-prepare", MOD.IDLE_STALE_ISSUANCE_CONTROL,
                                            MOD.IDLE_STALE_RUNTIME),
                         (MOD.IDLE_STALE_ISSUER_CI, MOD.IDLE_STALE_ISSUER_SHA))
        for pair in ((CONTROL, MOD.IDLE_STALE_RUNTIME), (MOD.IDLE_STALE_ISSUANCE_CONTROL, RUNTIME)):
            with self.assertRaisesRegex(ValueError, "V4_IDLE_STALE_ISSUANCE_IDENTITY_MISMATCH"):
                MOD.issuer_identity("isolated-prepare", *pair)

    def test_entry_hold_issuance_uses_the_exact_readonly_issuer_for_its_candidate(self):
        workflow = (ROOT / ".github/workflows/disdex-stable4-v4-scoped-certification.yml").read_text()
        self.assertIn(f"V4_ENTRY_HOLD_ISSUANCE_PLAN_SHA: {MOD.ENTRY_HOLD_ISSUANCE_CONTROL}", workflow)
        self.assertEqual(MOD.issuer_identity("isolated-prepare", MOD.ENTRY_HOLD_ISSUANCE_CONTROL,
                                            MOD.ENTRY_HOLD_RUNTIME),
                         (MOD.IDLE_STALE_ISSUER_CI, MOD.IDLE_STALE_ISSUER_SHA))
        for pair in ((CONTROL, MOD.ENTRY_HOLD_RUNTIME), (MOD.ENTRY_HOLD_ISSUANCE_CONTROL, RUNTIME)):
            with self.assertRaisesRegex(ValueError, "V4_ENTRY_HOLD_ISSUANCE_IDENTITY_MISMATCH"):
                MOD.issuer_identity("isolated-prepare", *pair)

    def test_reconciled_entry_issuance_rejects_mixed_control_and_runtime(self):
        workflow = (ROOT / ".github/workflows/disdex-stable4-v4-scoped-certification.yml").read_text()
        self.assertIn(f"V4_ENTRY_ROUNDTRIP_ISSUANCE_PLAN_SHA: {MOD.ENTRY_ROUNDTRIP_ISSUANCE_CONTROL}", workflow)
        self.assertIn(f"V4_ENTRY_ROUNDTRIP_ISSUER_SHA: {MOD.ENTRY_ROUNDTRIP_ISSUER_SHA}", workflow)
        self.assertIn("inputs.candidate_sha == env.V4_ENTRY_ROUNDTRIP_ISSUANCE_PLAN_SHA && "
                      "env.V4_ENTRY_ROUNDTRIP_ISSUER_SHA", workflow)
        self.assertEqual(MOD.issuer_identity("isolated-prepare", MOD.ENTRY_ROUNDTRIP_ISSUANCE_CONTROL,
                                            MOD.ENTRY_ROUNDTRIP_RUNTIME),
                         (MOD.ENTRY_ROUNDTRIP_ISSUER_CI, MOD.ENTRY_ROUNDTRIP_ISSUER_SHA))
        for pair in ((CONTROL, MOD.ENTRY_ROUNDTRIP_RUNTIME), (MOD.ENTRY_ROUNDTRIP_ISSUANCE_CONTROL, RUNTIME)):
            with self.assertRaisesRegex(ValueError, "V4_ENTRY_ROUNDTRIP_ISSUANCE_IDENTITY_MISMATCH"):
                MOD.issuer_identity("isolated-prepare", *pair)

    def test_monitor_goal_can_bind_dd_only_with_orders_disabled(self):
        goal = {"kind": "RESTORE_RUNNER_LIVE", "operation": "ALL_RUNNERS_LIVE_RESTORE",
                "scope": "FULL_PROJECT", "subject": "FULL_PROJECT", "ordersEnabled": False}
        self.assertTrue(MOD.is_monitor_binding_goal("bind-dd", goal))
        self.assertTrue(MOD.is_monitor_binding_goal("prepare-monitor", goal))
        self.assertFalse(MOD.is_monitor_binding_goal("prepare-monitor", {**goal, "ordersEnabled": True}))
        for mode in ("publish", "preflight", "arm-refresh"):
            self.assertFalse(MOD.is_monitor_binding_goal(mode, goal))
        self.assertFalse(MOD.is_monitor_binding_goal("bind-dd", {**goal, "ordersEnabled": True}))
        self.assertFalse(MOD.is_monitor_binding_goal("bind-dd", {**goal, "scope": "HYPE_TREND_LONG"}))

    def test_campaign_requires_exact_no_order_control_and_proof_digests(self):
        with tempfile.TemporaryDirectory() as directory:
            candidate = Path(directory).resolve()
            base = candidate / "docs/implementation"
            specs = base / "v4-scoped-certification" / GOAL
            specs.mkdir(parents=True)
            goal_dir = base / "goal-campaigns"
            goal_dir.mkdir()
            proof = {"bundle-plan.json": b"{\"bundle\":true}", "route-source-parity.json": b"{\"parity\":true}",
                     "v4-execution-tests.json": b"{\"tests\":true}"}
            plan = {"schema": "disdex-v4-scoped-hold-issuance-plan/v2", "sourceSha": RUNTIME, "ordersEnabled": False,
                    "scopedHold": {"bundlePlanSha256": MOD.hash_bytes(proof["bundle-plan.json"])},
                    "staticEvidenceSha256": {"routeSourceParity": MOD.hash_bytes(proof["route-source-parity.json"]),
                                             "v4ExecutionTests": MOD.hash_bytes(proof["v4-execution-tests.json"])}}
            proof["plan.json"] = json.dumps(plan).encode()
            goal = {"scope": MOD.SCOPE, "operation": MOD.OPERATION, "ordersEnabled": False,
                    "executionPlanSha256": MOD.hash_bytes(proof["plan.json"])}
            (goal_dir / (GOAL + ".json")).write_text(json.dumps(goal))
            for name, data in proof.items():
                (specs / name).write_bytes(data)
            with patch.object(MOD.subprocess, "check_output", return_value=CONTROL + "\n"):
                self.assertEqual(MOD.load_campaign(candidate, CONTROL, GOAL, "publish")[0], RUNTIME)
                (specs / "v4-execution-tests.json").write_bytes(b"{}")
                with self.assertRaisesRegex(ValueError, "STATIC_CONTENT_DIGEST_MISMATCH"):
                    MOD.load_campaign(candidate, CONTROL, GOAL, "publish")

    def test_runtime_ci_requires_the_exact_successful_trusted_run(self):
        run = {"head_sha": RUNTIME, "event": "workflow_dispatch", "status": "completed", "conclusion": "success",
               "repository": {"full_name": MOD.REPO}, "workflow_id": 7}
        contents = {"sha": "workflow-git-blob", "type": "file"}
        with patch.object(MOD, "api_json", side_effect=[run, {"path": MOD.CANDIDATE_WORKFLOW, "state": "active"}, contents, contents]):
            MOD.verify_runtime_ci("test", "123", RUNTIME)
        with patch.object(MOD, "api_json", return_value={**run, "head_sha": CONTROL}):
            with self.assertRaisesRegex(ValueError, "EXACT_RUNTIME_CI_REQUIRED"):
                MOD.verify_runtime_ci("test", "123", RUNTIME)

    def test_v4_only_goal_is_never_used_for_legacy_or_monitor_modes(self):
        owner = {"kind": "RESTORE_RUNNER_LIVE", "scope": "V12_V4", "subject": "V12_V4",
                 "operation": "V12_V4_SCOPED_ORDER_ENABLE", "ordersEnabled": True}
        for mode in MOD.V4_SCOPED_MODES:
            self.assertTrue(MOD.is_v4_individual_goal(mode, owner, True))
            self.assertFalse(MOD.is_v4_individual_goal(mode, owner, False))
            self.assertFalse(MOD.is_v4_individual_goal(mode, {**owner, "scope": MOD.SCOPE}, True))
        for mode in ("bind-dd", "publish", "prepare-monitor"):
            self.assertFalse(MOD.is_v4_individual_goal(mode, owner, True))

    def test_no_production_claim_from_a_non_master_workflow(self):
        with self.assertRaisesRegex(ValueError, "PROTECTED_WORKFLOW_REQUIRED"):
            MOD.main({"GITHUB_REF": "refs/heads/draft"})

    def test_only_pinned_timer_bytes_can_have_the_cadence_shortened(self):
        timer = b"[Timer]\nOnUnitActiveSec=15min\nRandomizedDelaySec=30s\nUnit=disdex-v4-dynamic-evidence-refresh@%i.service\n"
        with self.assertRaisesRegex(ValueError, "V4_REFRESH_TIMER_TEMPLATE_MISMATCH"):
            SCHEDULE.timer_bytes(timer)
        with patch.object(SCHEDULE,"TIMER_SHA256",SCHEDULE.sha(timer)):
            self.assertEqual(SCHEDULE.timer_bytes(timer),timer.replace(b"15min",b"5min").replace(b"30s",b"10s"))

    def test_shared_budget_storage_does_not_make_safety_state_writable(self):
        unit = (b"ReadWritePaths=/run/disdex-v4-evidence-refresh /etc/disdex/v12-v4-evidence "
                b"/var/lib/disdex/unified-deploy/v4-evidence\n"
                b"CapabilityBoundingSet=CAP_DAC_READ_SEARCH\nProtectSystem=strict\n")
        with patch.object(SCHEDULE,"SERVICE_SHA256",SCHEDULE.sha(unit)):
            updated = SCHEDULE.service_unit_bytes(unit)
        self.assertIn(b"/var/lib/disdex/unified-deploy/v4-evidence /var/lib/disdex/shared\n", updated)
        read_only = next(line for line in updated.splitlines() if line.startswith(b"ReadOnlyPaths="))
        for name in (b"kill-switch.json", b"crypto-daily-risk.json", b"margin-risk", b"pending-exposure.json", b"account-order.lock"):
            self.assertIn(b"/var/lib/disdex/shared/"+name, read_only)
        self.assertIn(b"ProtectSystem=strict\n", updated)
        self.assertNotIn(b"CAP_DAC_OVERRIDE", updated)

    def test_capacity_refresh_checks_the_installed_entry_and_matches_the_broker_overlay(self):
        for runtime in ("63e4c01df16e127647a73c8f11e20a4729bfd39c",
                        "5cfbf0fbc28879b6d53b8c3b51e5d8b8276bda0f"):
            with self.subTest(runtime=runtime):
                self.assert_reviewed_capacity_refresh(runtime)

    def assert_reviewed_capacity_refresh(self, runtime):
        release = Path("/home/deploy/disdex-trading/releases") / runtime
        stage = release / "deploy/v4-staged-overlay/files"
        timer = b"OnUnitActiveSec=15min\nRandomizedDelaySec=30s\n"
        service = (b"[Service]\nReadWritePaths=/run/disdex-v4-evidence-refresh /etc/disdex/v12-v4-evidence "
                   b"/var/lib/disdex/unified-deploy/v4-evidence\nCapabilityBoundingSet=CAP_DAC_READ_SEARCH\n")
        script = "scripts/ops/root/disdex-v4-dynamic-evidence-refresh.ts"
        budget = "lib/disdex-aster-global-rate-budget.ts"
        files = {release / "ops/systemd/disdex-v4-dynamic-evidence-refresh@.timer": timer,
                 release / "ops/systemd/disdex-v4-dynamic-evidence-refresh@.service": service,
                 release / script: b"reviewed script", stage / (budget + ".src"): b"reviewed budget"}
        with patch.object(SCHEDULE, "root_file", side_effect=lambda path: files[path]), \
             patch.object(SCHEDULE, "SERVICE_SHA256", SCHEDULE.sha(service)), \
             patch.object(SCHEDULE, "TIMER_SHA256", SCHEDULE.sha(timer)), \
             patch.object(SCHEDULE, "CAPACITY_REFRESH_ENTRY", SCHEDULE.sha(b"reviewed script")), \
             patch.object(SCHEDULE, "CAPACITY_REFRESH_FILES", {budget: SCHEDULE.sha(b"reviewed budget")}):
            new_service, new_timer = SCHEDULE.refresh_units_for_release(release)
            self.assertIn(f"BindReadOnlyPaths={stage.as_posix()}/{budget}.src:{release.as_posix()}/{budget}\n".encode(),
                          new_service)
            self.assertIn(b"OnUnitActiveSec=5min\n", new_timer)
            files[stage / (budget + ".src")] = b"changed budget"
            with self.assertRaisesRegex(ValueError, "V4_REFRESH_CAPACITY_OVERLAY_CHANGED"):
                SCHEDULE.refresh_units_for_release(release)

    def test_retire_only_the_superseded_inactive_runner_refresh_timer(self):
        old = "c" * 40
        unit = f"disdex-v12-v4@{old}.service"
        next_unit = f"disdex-v12-v4@{RUNTIME}.service"
        timer = f"disdex-v4-dynamic-evidence-refresh@{old}.timer"
        hold = b'{"scope":"GLOBAL","action":"HOLD_PROTECTED","active":true}'
        binding = {"bundlePlanSha256": "a" * 64, "killSwitchSha256": SCHEDULE.sha(hold)}
        plan = {"sourceSha": RUNTIME, "ordersEnabled": False, "scopedHold": binding}
        certificate = {"approvedSha": old, "scopedHold": binding,
                       "schema": "disdex-v12-v4-production-certification/v5"}
        old_pids = iter(("7", "0"))

        def ctl(*args):
            if args[0] == "disable":
                self.assertEqual(args, ("disable", "--now", timer))
                return ""
            name, prop = args[1], args[3]
            if prop == "MainPID":
                return next(old_pids) if name == unit else "123"
            if name == next_unit and prop == "WorkingDirectory":
                return f"/home/deploy/disdex-trading/releases/{RUNTIME}"
            if prop == "FragmentPath":
                return str(SCHEDULE.SYSTEMD / name)
            return "inactive" if prop == "ActiveState" else ""

        env = b"V12_V4_OPERATION_MODE=MONITOR_ONLY\0V12_V4_ORDERS_ENABLED=false\0"
        def read_file(path, allowed_uids=(0,)):
            if path == SCHEDULE.HOLD:
                self.assertEqual(allowed_uids, (0, 1000))
                return hold
            self.assertEqual(allowed_uids, (0,))
            return b"unit"

        with patch.object(SCHEDULE, "ctl", side_effect=ctl) as systemctl, \
             patch.object(SCHEDULE, "root_file", side_effect=read_file), \
             patch.object(SCHEDULE, "timer_bytes", return_value=b"unit"), \
             patch.object(SCHEDULE, "service_unit_bytes", return_value=b"unit"), \
             patch.object(Path, "exists", return_value=False), patch.object(Path, "is_symlink", return_value=False), \
             patch.object(Path, "read_bytes", return_value=env), patch("builtins.print") as printed:
            with self.assertRaisesRegex(ValueError, "OLD_RUNNER_STILL_ACTIVE"):
                SCHEDULE.retire_superseded_refresh(RUNTIME, plan, certificate)
            self.assertFalse(any(call.args[0] == "disable" for call in systemctl.call_args_list))
            SCHEDULE.retire_superseded_refresh(RUNTIME, plan, certificate)
            receipt = json.loads(printed.call_args.args[0])
            self.assertEqual(receipt["retiredSourceSha"], old)
            self.assertFalse(receipt["ordersEnabled"])
            self.assertEqual(receipt["ordersSent"], 0)

    def test_masked_predecessor_can_keep_the_existing_bundle_and_permit(self):
        old = "c" * 40
        bundle = "a" * 64
        child = "b" * 64
        hold = "d" * 64
        approval = "8f987580-4c83-4838-b18f-92c4c2f256bf"
        binding = {"bundlePlanSha256": bundle, "runnerPlanSha256": child, "killSwitchSha256": hold}
        plan = {"schema": "disdex-v4-scoped-hold-issuance-plan/v3"}
        permit = SCHEDULE.PERMIT_ROOT / "V12_V4" / (old + ".order-enable.json")
        activation = SCHEDULE.PERMIT_ROOT / "bundles" / (bundle + ".active.json")
        old_unit = f"disdex-v12-v4@{old}.service"
        records = {
            permit: json.dumps({"schema": "disdex-runner-scoped-order-permit/v2", "approvedSha": old,
                                "runner": "V12_V4", "scope": "V12_V4", "planSha256": child,
                                "approvalId": approval, "bundleActivationPlanSha256": bundle,
                                "killSwitchSha256": hold, "ordersEnabled": True}).encode(),
            activation: json.dumps({"schema": "disdex-runner-bundle-activation/v1", "executionPlanSha256": bundle,
                                    "killSwitchSha256": hold, "approvalId": approval, "active": True,
                                    "runners": [{"runner": "V12_V4", "sourceSha": old, "planSha256": child},
                                                {"runner": "PENGU_V8", "sourceSha": old, "planSha256": child}]}).encode(),
        }
        def unit_property(*args):
            return {"MainPID": "0", "UnitFileState": "masked", "LoadState": "masked"}[args[3]]
        with patch.object(Path, "exists", lambda path: path in records), \
             patch.object(Path, "is_symlink", return_value=False), \
             patch.object(SCHEDULE, "root_file", side_effect=records.__getitem__), \
             patch.object(SCHEDULE, "ctl", side_effect=unit_property), \
             patch.object(SCHEDULE, "assert_root_mask") as verify_mask:
            self.assertEqual(SCHEDULE.retiring_authority(old, old_unit, binding, plan), records)
            verify_mask.assert_called_once_with(old_unit)
            with self.assertRaisesRegex(ValueError, "ORDER_AUTHORITY_PRESENT"):
                SCHEDULE.retiring_authority(old, old_unit, binding, {})
            with self.assertRaisesRegex(ValueError, "OLD_AUTHORITY_MISMATCH"):
                SCHEDULE.retiring_authority(old, old_unit, {**binding, "runnerPlanSha256": "e" * 64}, plan)


if __name__ == "__main__":
    unittest.main()
