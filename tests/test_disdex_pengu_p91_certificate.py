import importlib
import json
import os
from pathlib import Path
import sys
import types
import unittest
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts/ops/deploy"))
if sys.platform == "win32":
    sys.modules.setdefault("fcntl", types.SimpleNamespace(LOCK_EX=2, LOCK_SH=1, LOCK_NB=4, LOCK_UN=8))
issuer = importlib.import_module("disdex_pengu_p91_certificate")
action = importlib.import_module("disdex_pengu_p91_certificate_action")


class PenguP91CertificateTest(unittest.TestCase):
    def test_certificate_signing_bytes_match_native_verifier_abi(self):
        proof = "a" * 64
        now = 1796828000000
        payload, raw = issuer.certificate_fields(proof, now)
        self.assertEqual(json.loads(raw), [
            issuer.CERT_SCHEMA, issuer.CONTRACT, issuer.SOURCE, proof, now, now + 604800000,
        ])
        self.assertEqual(payload["runtimeSha"], issuer.SOURCE)
        with self.assertRaisesRegex(ValueError, "P91_CERTIFICATE_INPUT_INVALID"):
            issuer.certificate_fields("0" * 64, now)

    def test_plan_never_grants_orders_or_accepts_an_incomplete_source_inventory(self):
        plan = json.loads((ROOT / "docs/implementation/pengu-p91-certificate/plan.json").read_bytes())
        with patch.object(issuer.system, "immutable_bytes") as read:
            with self.assertRaisesRegex(ValueError, "P91_CERTIFICATE_PLAN_INVALID"):
                issuer.verify_plan({**plan, "ordersEnabled": True}, ROOT)
            with self.assertRaisesRegex(ValueError, "P91_CERTIFICATE_SOURCE_LIST_INCOMPLETE"):
                issuer.verify_plan({**plan, "sourceSha256": {}}, ROOT)
            read.assert_not_called()

    def test_protected_action_reads_pinned_plan_from_its_checkout(self):
        candidate = "a" * 40
        environment = {
            "GITHUB_REPOSITORY": action.REPO, "GITHUB_REF": "refs/heads/master",
            "GITHUB_ACTOR": "dunamishajime-bit", "GITHUB_EVENT_NAME": "workflow_dispatch",
            "GITHUB_RUN_ID": "456", "GITHUB_TOKEN": "fixture",
            "P91_CONTROL_SHA": candidate, "P91_CONTROL_CI": "123",
            "P91_MODE": "preflight", "P91_VPS_HOST": action.HOST,
        }
        with (
            patch.dict(os.environ, environment, clear=True),
            patch.object(action.Path, "cwd", return_value=ROOT),
            patch.object(action.subprocess, "check_output", return_value=candidate),
            patch.object(action, "verify_runtime_ci", side_effect=RuntimeError("offline CI boundary")) as ci,
        ):
            with self.assertRaisesRegex(RuntimeError, "offline CI boundary"):
                action.main()
        ci.assert_called_once_with("fixture", "123", candidate)

    def test_publication_preflight_calls_packaged_pengu_lineage_check_before_signed_get(self):
        row = {"scope": issuer.SCOPE, "sha": issuer.PREVIOUS, "unit": issuer.PREVIOUS + ".service"}
        states = {issuer.SCOPE: {}}
        ledger = dict(runtimeCommitSha=issuer.PREVIOUS, mode="LIVE", version=2,
                      strategyId="PENGU_DUAL_LS_V2_FINAL", pending=None, position=None,
                      riskOverlay={"valid": True})
        meta = {"uid": 1000, "gid": 1000}
        with (
            patch.object(issuer.system, "snapshot", return_value=(None, {"runners": [row]}, states)),
            patch.object(issuer.system, "active", return_value=True),
            patch.object(issuer.system, "immutable_bytes", return_value=(issuer.SOURCE + "\n").encode()),
            patch.object(issuer.system.boot, "run_state", return_value={"MainPID": "0", "ActiveState": "inactive"}),
            patch.object(issuer.system, "flat_local_state"),
            patch.object(issuer.lineage, "read_known_file", return_value=(meta, json.dumps(ledger).encode())) as read,
            patch.object(issuer.gate, "_safe_flat_get", return_value={"positions": 0, "orders": 0}) as venue,
        ):
            _, _, signed = issuer.production_baseline()
            self.assertEqual(signed, {"positions": 0, "orders": 0})
            venue.assert_called_once()
            venue.reset_mock()
            read.return_value = meta, json.dumps({**ledger, "pending": {"clientId": "pending"}}).encode()
            with self.assertRaisesRegex(ValueError, "CAPACITY_PENGU_PREDECESSOR_NOT_FLAT"):
                issuer.production_baseline()
            venue.assert_not_called()

    def test_safety_ci_must_test_exact_runtime_and_the_dedicated_job(self):
        run = {"head_sha": issuer.SOURCE, "status": "completed", "conclusion": "success",
               "repository": {"full_name": action.REPO}}
        job = {"jobs": [{"name": "source-and-safety", "conclusion": "success"}]}
        with patch.object(action, "api_json", side_effect=[run, job]):
            action.verify_safety_ci("fixture", "123")
        with patch.object(action, "api_json", side_effect=[run, {"jobs": []}]):
            with self.assertRaisesRegex(ValueError, "P91_SAFETY_CI_NOT_PASSED"):
                action.verify_safety_ci("fixture", "123")
        with patch.object(action, "api_json", return_value={**run, "head_sha": "f" * 40}):
            with self.assertRaisesRegex(ValueError, "P91_SAFETY_CI_NOT_EXACT"):
                action.verify_safety_ci("fixture", "123")


if __name__ == "__main__":
    unittest.main()
