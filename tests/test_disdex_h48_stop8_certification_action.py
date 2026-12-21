import base64
import io
import json
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch
from urllib.error import HTTPError

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts" / "ops" / "deploy"))
import disdex_h48_stop8_certification_action as transport

RUNTIME = "a" * 40
CONTROL = "b" * 40
GOAL = "e5d30409-7420-4347-bdbc-95ba4bb5a790"


class H48Stop8CertificateTransportTests(unittest.TestCase):
    def test_private_permit_packet_has_self_contained_root_imports(self):
        names = transport.PREACTIVATION_FILES + transport.PERMIT_FILES
        self.assertFalse(set(names) & set(transport.RENEWAL_FILES))
        with tempfile.TemporaryDirectory() as directory:
            for name in names:
                shutil.copyfile(Path(transport.__file__).with_name(name), Path(directory) / name)
            result = subprocess.run([
                sys.executable, "-I", "-B", "-c",
                "import sys; sys.path.insert(0, sys.argv[1]); "
                "from disdex_owner_approval import acquire_deployment_lock; "
                "import disdex_h48_stop8_permit_commit",
                directory,
            ], capture_output=True, text=True, timeout=10)
        self.assertEqual(result.returncode, 0, result.stderr)

    def test_successor_is_bound_to_exact_current_v4_and_ci_for_prepare_and_renew(self):
        source = transport.GUARD_SUCCESSOR_RUNTIME_SHA
        for renewing in (False, True):
            with self.subTest(renewing=renewing), patch.object(transport, "verify_runtime_ci") as ci, \
                 patch.object(transport, "verified_source_digest", return_value="a" * 64):
                proof = transport.read_companion_v4_proof("github", transport.V4_ENTRY_HOLD_RECOVERY_CI,
                                                         source, renewing=renewing)
                self.assertEqual(proof["sourceSha"], transport.V4_ENTRY_HOLD_RECOVERY)
                ci.assert_called_once_with("github", transport.V4_ENTRY_HOLD_RECOVERY_CI,
                                           transport.V4_ENTRY_HOLD_RECOVERY)
                with self.assertRaisesRegex(ValueError, "H48_UNREVIEWED_COMPANION_PAIR"):
                    transport.read_companion_v4_proof("github", "48302880204", source, renewing=renewing)

    def test_reconciled_v4_ci_is_accepted_only_for_existing_successor_renewal(self):
        run = transport.V4_ENTRY_ROUNDTRIP_RECOVERY_CI
        with (patch.object(transport, "verify_runtime_ci") as verify,
              patch.object(transport, "verified_source_digest", return_value="a" * 64)):
            proof = transport.read_companion_v4_proof("github", run, transport.GUARD_SUCCESSOR_RUNTIME_SHA, renewing=True)
            self.assertEqual(proof["sourceSha"], transport.V4_ENTRY_ROUNDTRIP_RECOVERY)
            verify.assert_called_once_with("github", run, transport.V4_ENTRY_ROUNDTRIP_RECOVERY)
        with self.assertRaisesRegex(ValueError, "H48_UNREVIEWED_COMPANION_PAIR"):
            transport.read_companion_v4_proof("github", run, transport.GUARD_SUCCESSOR_RUNTIME_SHA)

    def test_market_read_runtime_requires_the_exact_roundtrip_companion_and_ci(self):
        source = transport.HYPE_MARKET_READ_RUNTIME_SHA
        run = transport.V4_ENTRY_ROUNDTRIP_RECOVERY_CI
        for renewing in (False, True):
            with (self.subTest(renewing=renewing),
                  patch.object(transport, "verify_runtime_ci") as verify,
                  patch.object(transport, "verified_source_digest", return_value="a" * 64)):
                proof = transport.read_companion_v4_proof("github", run, source, renewing=renewing)
                self.assertEqual(proof["sourceSha"], transport.V4_ENTRY_ROUNDTRIP_RECOVERY)
                verify.assert_called_once_with("github", run, transport.V4_ENTRY_ROUNDTRIP_RECOVERY)
                with self.assertRaisesRegex(ValueError, "H48_UNREVIEWED_COMPANION_PAIR"):
                    transport.read_companion_v4_proof("github", transport.V4_ENTRY_HOLD_RECOVERY_CI,
                                                     source, renewing=renewing)

    def test_certificate_rotation_modes_reach_the_exact_campaign_gate(self):
        env = {
            "GITHUB_REPOSITORY": transport.REPO, "GITHUB_REF": "refs/heads/master",
            "GITHUB_ACTOR": "dunamishajime-bit", "GITHUB_EVENT_NAME": "workflow_dispatch",
            "GITHUB_RUN_ID": "72", "H48_CONTROL_SHA": CONTROL, "H48_GOAL_ID": GOAL,
            "H48_CONTROL_CI": "70", "H48_RUNTIME_CI": "71", "H48_VPS_HOST": transport.HOST,
            "H48_MAINTENANCE_ENABLED": "true",
        }
        cases = (("certificate-prepare-renewal", ""), ("certificate-apply-renewal", "69"))
        for mode, predecessor in cases:
            with self.subTest(mode=mode), patch.object(transport, "load_campaign", side_effect=ValueError(
                "EXACT_CAMPAIGN_CHECK_REACHED",
            )) as campaign:
                with self.assertRaisesRegex(ValueError, "EXACT_CAMPAIGN_CHECK_REACHED"):
                    transport.main({**env, "H48_MODE": mode, "H48_CERTIFICATE_PREPARE_RUN": predecessor})
                campaign.assert_called_once()

    def test_transport_error_reports_http_status_without_echoing_url_or_body(self):
        failure = HTTPError("https://example.test/private", 504, "secret response body", {}, None)
        self.assertEqual(transport.safe_error(failure), "H48_STOP8_HTTP_504")
        self.assertEqual(transport.safe_error(ValueError("H48_STOP8_PLAN_INVALID")), "H48_STOP8_PLAN_INVALID")
        self.assertEqual(transport.safe_error(ValueError("secret payload")), "H48_STOP8_CERTIFICATION_ACTION_BLOCKED")

    def test_owner_bridge_reports_only_the_safe_conflict_code(self):
        cases = [
            ({"error": "GOAL_CI_WORKFLOW_MODIFIED", "token": "test-secret"},
             "H48_STOP8_OWNER_BRIDGE_GOAL_CI_WORKFLOW_MODIFIED"),
            ({"error": "untrusted response: test-secret"}, "H48_STOP8_OWNER_BRIDGE_HTTP_409"),
        ]
        for payload, expected in cases:
            with self.subTest(expected=expected):
                failure = HTTPError("https://example.test/private", 409, "private", {},
                                    io.BytesIO(json.dumps(payload).encode()))
                with patch.object(transport, "api_json", side_effect=failure):
                    with self.assertRaises(ValueError) as rejected:
                        transport.owner_bridge_request("test-secret", "claim_goal_release", GOAL)
                self.assertEqual(transport.safe_error(rejected.exception), expected)

    def test_preactivation_binds_fixed_v4_retry_release_and_its_ci(self):
        with patch.object(transport, "verify_runtime_ci") as ci, \
             patch.object(transport, "verified_source_digest", return_value="a" * 64) as files:
            proof = transport.read_companion_v4_proof("github", "12345")
        self.assertEqual(proof["sourceSha"], "c23a63e8e89c9869869c42de1df0a90d9261b23b")
        ci.assert_called_once_with("github", "12345", proof["sourceSha"])
        self.assertEqual(set(proof["files"]), set(transport.V4_FILES))
        self.assertIn("lib/v12-v4-hype-shadow-peer.ts", proof["files"])
        self.assertTrue(all(call.args[1] == proof["sourceSha"] for call in files.call_args_list))
        with self.assertRaisesRegex(ValueError, "H48_COMPATIBLE_V4_CI_REQUIRED"):
            transport.read_companion_v4_proof("github", "")

    def test_metadata_normalization_uses_exact_git_blob_bytes(self):
        path = "scripts/disdex-hype-h48-native-live.ts"
        raw = b"approved source\n"
        blob = {"type": "file", "path": path, "encoding": "base64",
                "content": base64.b64encode(raw).decode(), "size": len(raw)}
        with patch.object(transport, "api_json", return_value=blob) as get:
            self.assertEqual(transport.verified_source_digest("test", RUNTIME, path), transport.digest(raw))
            self.assertTrue(get.call_args.args[0].endswith(f"/{path}?ref={RUNTIME}"))
        with patch.object(transport, "api_json", return_value={**blob, "size": len(raw) + 1}):
            with self.assertRaisesRegex(ValueError, "H48_STOP8_IMMUTABLE_SOURCE_INVALID"):
                transport.verified_source_digest("test", RUNTIME, path)

    def test_capacity_hype_binds_only_the_capacity_v4_companion(self):
        capacity_hype = "6d10d5f20fa0c0f1c018d2157cea6543be016506"
        capacity_v4 = "63e4c01df16e127647a73c8f11e20a4729bfd39c"
        with patch.object(transport,"verify_runtime_ci") as ci, \
             patch.object(transport,"verified_source_digest",return_value="a"*64):
            proof = transport.read_companion_v4_proof("github","47963528088",capacity_hype)
        self.assertEqual(proof["sourceSha"],capacity_v4)
        ci.assert_called_once_with("github","47963528088",capacity_v4)
        with self.assertRaisesRegex(ValueError,"H48_UNREVIEWED_COMPANION_PAIR"):
            transport.read_companion_v4_proof("github","47963528088","b"*40)

    def test_guard_hype_binds_only_the_current_v4_release(self):
        v4 = "feb2a1de035ec3f504049398876c28ccef6136f4"
        with patch.object(transport, "verify_runtime_ci") as ci, \
             patch.object(transport, "verified_source_digest", return_value="a" * 64):
            proof = transport.read_companion_v4_proof("github", "48302880204", transport.GUARD_RUNTIME_SHA)
        self.assertEqual(proof["sourceSha"], v4)
        ci.assert_called_once_with("github", "48302880204", v4)
        self.assertEqual(set(proof["files"]), set(transport.V4_FILES))

    def test_guard_hype_renewal_accepts_only_the_reviewed_v4_companion_for_each_ci(self):
        for run, v4 in (
            ("48438966207", "c46ce929d783651357a63d60422bde49a42926a9"),
            ("49038956954", "802717a8986f9207257d8b724539c55c07e499e9"),
            ("49064827367", "df6aee89bf0243cef89ee741a53858129a9647ec"),
            ("49089497366", "0d63db5d3bb1b39bbdaf29d00a0f7e921a6e408d"),
            ("49155014522", "9a9987e6c855a942212d82c1f5715346da8efb9a"),
            ("49184642107", "8d871a78f3c1632678d833653d3d91b9283b8ce2"),
            ("49421366168", "e827bea3f1865967e3871e321a4c3c6b4e60cf37"),
            ("49683579476", "19a179afc7a882acf0d5fa12cf296520682a03bb"),
        ):
            with self.subTest(run=run):
                with patch.object(transport, "verify_runtime_ci") as ci, \
                     patch.object(transport, "verified_source_digest", return_value="a" * 64):
                    proof = transport.read_companion_v4_proof("github", run, transport.GUARD_RUNTIME_SHA, renewing=True)
                self.assertEqual(proof["sourceSha"], v4)
                ci.assert_called_once_with("github", run, v4)
                with patch.object(transport, "verify_runtime_ci") as ci, \
                     patch.object(transport, "verified_source_digest", return_value="a" * 64):
                    normal = transport.read_companion_v4_proof("github", run, transport.GUARD_RUNTIME_SHA)
                self.assertNotEqual(normal["sourceSha"], v4)
                ci.assert_called_once_with("github", run, normal["sourceSha"])

    def test_legacy_and_wrong_collateral_cannot_build_an_issuer_campaign(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary).resolve()
            folder = root / "docs" / "implementation"
            goals = folder / "goal-campaigns"
            proofs = folder / "h48-stop8-certification" / GOAL
            goals.mkdir(parents=True)
            proofs.mkdir(parents=True)
            plan = {
                "schema": "disdex-h48-stop8-certificate-plan/v2", "sourceSha": RUNTIME,
                "operation": transport.OPERATION, "scope": transport.SCOPE, "policy": transport.POLICY,
                "certificateOnly": True, "separateOrderPermitRequired": True, "residentStopRequired": True,
                "residentTakeProfitRequired": False, "holdHours": 48, "stopTriggerPct": 8,
                "targetHypeGross": 1.5, "sizingAsset": "USDT", "sizingAccount": "ASTER_FUTURES",
            }
            envelope = {
                "kind": "SWITCH_STRATEGY_LOGIC", "scope": transport.SCOPE, "subject": transport.SCOPE,
                "operation": transport.OPERATION, "strategyId": transport.POLICY, "ordersEnabled": True,
                "target": transport.HOST, "runtimeSourceSha": RUNTIME,
            }

            def stage(p):
                raw = json.dumps(p).encode()
                (proofs / "plan.json").write_bytes(raw)
                (goals / (GOAL + ".json")).write_text(json.dumps(
                    {**envelope, "executionPlanSha256": transport.digest(raw)}))
                return raw

            with patch.object(transport.subprocess, "check_output", return_value=CONTROL + "\n"):
                raw = stage(plan)
                self.assertEqual(transport.load_campaign(root, CONTROL, GOAL)[2:], (transport.digest(raw), raw))
                for change in ({"sourceSha": CONTROL}, {"sizingAsset": "USDF"}, {"stopTriggerPct": None},
                               {"policy": "H48_TIME_ONLY"}, {"targetHypeGross": 1},
                               {"certificateOnly": False}, {"separateOrderPermitRequired": False}):
                    stage({**plan, **change})
                    with self.assertRaisesRegex(ValueError, "H48_STOP8_PROTECTED_RUNTIME_PLAN_REQUIRED"):
                        transport.load_campaign(root, CONTROL, GOAL)

    def test_non_master_never_calls_the_approval_bridge(self):
        with patch.object(transport, "api_json") as bridge:
            with self.assertRaisesRegex(ValueError, "PROTECTED_WORKFLOW_REQUIRED"):
                transport.main({"GITHUB_REF": "refs/heads/draft"})
            bridge.assert_not_called()

    def test_workflow_keeps_the_scoped_commit_as_a_separate_protected_mode(self):
        workflow = (ROOT / ".github/workflows/disdex-stable4-h48-stop8-certification.yml").read_text()
        self.assertIn("name: disdex-production", workflow)
        self.assertIn("github.actor == 'dunamishajime-bit'", workflow)
        self.assertIn("options: [preflight, publish, permit-preflight, prepare-unit, bind-dd, preactivate, "
                      "permit-activate, permit-prepare-private, permit-renew-capacity, permit-reauthorize-expired, "
                      "permit-recover-capacity-lease, certificate-prepare-renewal, certificate-apply-renewal, "
                      "certificate-repair-projection, recover-shadow-timeout]", workflow)
        self.assertIn("if: inputs.mode == 'permit-activate' && inputs.permit_runtime == 'legacy'", workflow)
        self.assertIn("if: (inputs.mode == 'permit-activate' || inputs.mode == 'permit-prepare-private' || inputs.mode == 'permit-renew-capacity' || inputs.mode == 'permit-recover-capacity-lease') && inputs.permit_runtime == 'aster-capacity'", workflow)
        self.assertIn(f"ref: {transport.PERMIT_RUNTIME_SHA}", workflow)
        self.assertIn('bind_live_dd_source(sys.argv[1], "HYPE", sys.argv[2])',
                      Path(transport.__file__).read_text(encoding="utf-8"))
        self.assertNotIn("options: [preflight, execute", workflow)


if __name__ == "__main__":
    unittest.main()
