
"""Review-only synthetic cases for the exact V4 peer-settlement control."""
import json
from pathlib import Path, PurePosixPath
import shlex
import sys
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts/ops/deploy"))
import disdex_v4_budget_repair_live as mod


class ExactV4PeerSettlementControl(unittest.TestCase):
    def setUp(self):
        self.plan = {
            "previousSourceSha": mod.V4_DD_REJECTION_REPAIR,
            "sourceSha": mod.V4_Q102_CONFIRMED_STOP_WAIT,
            "bundlePlanSha256": "a" * 64,
            "childPlanSha256": "b" * 64,
            "issuancePlanSha256": "c" * 64,
            "issuanceControlSha": "d" * 40,
        }
        self.target = mod.transition_from_plan(self.plan, active=True)

    def test_reject_other_pairs_and_missing_root_plan(self):
        self.assertTrue(self.target.active_predecessor)
        unknown = "9" * 40
        for edits in (
            {"sourceSha": unknown}, {"previousSourceSha": unknown},
            {"sourceSha": self.target.predecessor, "previousSourceSha": self.target.source},
            {"previousSourceSha": mod.V4_GUARD_RECOVERY}, {"childPlanSha256": ""},
        ):
            with self.assertRaisesRegex(ValueError, "V4_ACTIVE_TRANSITION_INVALID"):
                mod.transition_from_plan({**self.plan, **edits}, active=True)
        self.assertNotEqual(mod.transition_from_plan(self.plan, active=False).source, self.target.source)

    def test_renders_canonical_guard_in_staged_runtime_and_checks_effective_env(self):
        places = {name: Path("/fixture") / name for name in ("dropin_dir", "overlay_source", "common", "env")}
        with (
            patch.object(mod, "read_broker_template", return_value=b"synthetic-broker"),
            patch.object(mod.gate, "RELEASE_ROOT", PurePosixPath("/home/deploy/disdex-trading/releases")),
        ):
            rows = mod.read_configs({"artifacts": []}, places, self.target)
        exec_start = next(line for line in rows[places["dropin_dir"] / mod.FINAL].decode().splitlines()
                          if line.startswith("ExecStart=/bin/sh -ec "))
        exports = shlex.split(shlex.split(exec_start.removeprefix("ExecStart="))[2].split(";", 1)[0])[1:]
        for name, value in mod.gate.V4_MARGIN_GUARD_ENV.items():
            self.assertEqual([x for x in exports if x.startswith(name + "=")], [f"{name}={value}"])
        env = [f"{key}={value}".encode() for key, value in mod.gate.V4_MARGIN_GUARD_ENV.items()]
        self.assertTrue(env)
        mod.verify_canonical_v4_margin_guard_env(self.target.source, env)
        for corrupted in (env[1:], env + env[:1], [env[0].split(b"=", 1)[0] + b"=invalid", *env[1:]]):
            with self.assertRaisesRegex(ValueError, "V4_REPAIR_EFFECTIVE_MARGIN_GUARD_MISMATCH"):
                mod.verify_canonical_v4_margin_guard_env(self.target.source, corrupted)

    def test_only_reviewed_hype_engine_and_exact_refresh_target_change(self):
        digest = "e" * 64
        self.assertEqual(mod.expected_hype_companion_digest(self.target, "lib/v12-v4-runner-engine.ts", digest),
                         "a54232a2764d454cb623ee8727bfa57a3671af3d8208ef5a28cc7b5120a33879")
        self.assertEqual(mod.expected_hype_companion_digest(self.target, "lib/v12-v4-hype-native-peer.ts", digest), digest)
        self.assertEqual(mod.v4_public_paths(self.target.source)["refreshLease"].name, self.target.source + ".json")
        self.assertIn(self.target.source, mod.refresh.CAPACITY_V4_RELEASES)
        with self.assertRaisesRegex(ValueError, "CAPACITY_V4_AUTHORITY_SOURCE_INVALID"):
            mod.v4_public_paths("9" * 40)

    def test_foreign_position_pending_intent_and_active_stop_remain_hard_blocks(self):
        obj = object.__new__(mod.Repair)
        obj._transition = self.target
        journal = {"schema": 2, "releaseSha": self.target.predecessor,
                   "state": {"foreign": [], "legs": {"leg": {"status": "CLOSED"}}},
                   "intents": {"intent": {"stage": "TERMINAL"}},
                   "protections": {"protection": {"phase": "CLOSED"}}}
        with patch.object(mod, "read_known_file", side_effect=lambda *_: ({"uid": 1000}, json.dumps(journal).encode())):
            obj.verify_predecessor_state()
            journal["state"]["foreign"] = [{"owner": "Q102", "qty": 1}]
            with self.assertRaisesRegex(ValueError, "V4_ACTIVE_LOCAL_EXECUTION_NOT_FLAT"):
                obj.verify_predecessor_state()
            journal["state"]["foreign"] = []
            journal["intents"]["intent"]["stage"] = "UNKNOWN"
            with self.assertRaisesRegex(ValueError, "V4_ACTIVE_LOCAL_EXECUTION_NOT_FLAT"):
                obj.verify_predecessor_state()
            journal["intents"]["intent"]["stage"] = "TERMINAL"
            journal["protections"]["protection"]["phase"] = "STOP_CONFIRMED"
            with self.assertRaisesRegex(ValueError, "V4_ACTIVE_LOCAL_EXECUTION_NOT_FLAT"):
                obj.verify_predecessor_state()


if __name__ == "__main__":
    unittest.main()
