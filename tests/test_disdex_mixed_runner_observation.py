import importlib.util
import unittest
from pathlib import Path
from unittest.mock import patch


SOURCE = Path(__file__).resolve().parents[1] / "scripts/ops/root/disdex-mixed-runner-observation.py"
SPEC = importlib.util.spec_from_file_location("mixed_observation", SOURCE)
observation = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(observation)


class MixedRunnerObservationTests(unittest.TestCase):
    def test_tick_requires_completed_time_release_unit_and_cgroup(self):
        sha = "a" * 40
        unit = f"example@{sha}.service"
        now = 9_000_000
        tick = {
            "schema": "disdex-runner-tick/v1",
            "expectedSha": sha, "runtimeSha": sha, "serviceUnit": unit,
            "tickCompletedAt": now - 1, "mainPid": 22, "newOrdersAllowed": False,
        }
        cases = [
            ({}, "CURRENT"),
            ({"tickCompletedAt": None}, "TICK_TIME_MISSING"),
            ({"tickCompletedAt": True}, "TICK_TIME_INVALID"),
            ({"tickCompletedAt": now + 1}, "TICK_TIME_FUTURE"),
            ({"tickCompletedAt": now - 180_001}, "TICK_STALE"),
            ({"runtimeSha": "b" * 40}, "TICK_IDENTITY_MISMATCH"),
            ({"serviceUnit": "wrong.service"}, "TICK_IDENTITY_MISMATCH"),
            ({"mainPid": 99}, "TICK_PROCESS_MISMATCH"),
        ]
        for changes, expected in cases:
            with self.subTest(changes=changes):
                self.assertEqual(observation.tick_freshness(
                    {**tick, **changes}, sha, unit, now, 180_000, lambda pid: pid == 22,
                ), expected)

    def test_single_runner_failure_keeps_other_observations(self):
        pins = {"schema": "disdex-runner-pin-manifest/v1", "target": "professional-dismanager.net",
                "runners": {key: {} for key in (*observation.RUNNERS, *observation.GUARDS)}}

        def runner(key, _pin, _now):
            if key == "QUALITY102_CAUSAL_V1":
                raise FileNotFoundError
            return {"status": "CURRENT", "runnerReportsNewOrdersAllowed": False}

        with (patch.object(observation, "trusted_json", return_value=pins),
              patch.object(Path, "read_bytes", return_value=b'{"active":true,"scope":"GLOBAL"}'),
              patch.object(observation, "observe_runner", side_effect=runner),
              patch.object(observation, "observe_guard", return_value={"status": "CURRENT"})):
            snapshot = observation.observe()

        self.assertEqual(len(snapshot["runners"]), 7)
        self.assertEqual(snapshot["alertCount"], 1)
        self.assertEqual(snapshot["runners"]["QUALITY102_CAUSAL_V1"]["status"], "EVIDENCE_UNAVAILABLE")
        self.assertEqual(snapshot["runners"]["V12_V4"]["status"], "CURRENT")
        self.assertIs(snapshot["runners"]["V12_V4"]["runnerReportsNewOrdersAllowed"], False)
        self.assertIs(snapshot["globalHold"]["active"], True)

    def test_native_hype_requires_separate_exact_permit(self):
        canonical = {"sha": "a" * 40}
        permit = {"schema": "disdex-h48-stop8-scoped-order-permit/v2",
                  "approvedSha": observation.HYPE_SHA, "scope": observation.HYPE}
        with patch.object(observation, "trusted_json", return_value=permit):
            self.assertEqual(observation.hype_pin(canonical)["sha"], observation.HYPE_SHA)
        with patch.object(observation, "trusted_json", return_value={**permit, "approvedSha": canonical["sha"]}):
            with self.assertRaisesRegex(ValueError, "HYPE_NATIVE_PIN_UNVERIFIED"):
                observation.hype_pin(canonical)


if __name__ == "__main__":
    unittest.main()
