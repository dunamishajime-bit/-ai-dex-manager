import hashlib
import importlib.util
import json
import unittest
from pathlib import Path
from unittest.mock import Mock, patch


SOURCE = Path(__file__).resolve().parents[1] / "scripts/ops/root/disdex-mixed-runner-observation.py"
SPEC = importlib.util.spec_from_file_location("mixed_observation", SOURCE)
observation = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(observation)


class MixedRunnerObservationTests(unittest.TestCase):
    def test_tick_written_during_process_scan_is_compared_to_the_read_clock(self):
        started = 1_000_000
        read_at = started + 180
        sha, unit = "a" * 40, "v52-fixture"
        tick = {"schema": "disdex-runner-tick/v1", "mainPid": 72,
                "expectedSha": sha, "runtimeSha": sha, "serviceUnit": unit,
                "status": "market-closed", "newOrdersAllowed": False}
        for completed, expected in (
            (started + 101, "CURRENT"), (read_at, "CURRENT"),
            (read_at + 1, "TICK_TIME_FUTURE"),
            (read_at - 900_001, "TICK_STALE"),
        ):
            with self.subTest(completed=completed), \
                    patch.object(observation, "pinned_unit", return_value=(sha, unit, Path("."))), \
                    patch.object(observation, "observe_process", return_value=({"mainPid": 72}, "group", None)), \
                    patch.object(observation, "inspect_safely", return_value={"status": "CURRENT"}), \
                    patch.object(observation, "in_unit", return_value=True), \
                    patch.object(Path, "read_bytes", return_value=json.dumps(
                        {**tick, "tickCompletedAt": completed}).encode()), \
                    patch.object(observation.time, "time_ns", return_value=read_at * 1_000_000):
                result = observation.observe_runner("V52", {"sha": sha}, started)
                self.assertEqual(result["status"], expected)
                self.assertEqual(result["tickObservedAt"], read_at)
                self.assertEqual(result["processStatus"], "CURRENT")
                self.assertFalse(result["runnerReportsNewOrdersAllowed"])

    def test_idle_unselected_route_requires_verified_flat_and_current_no_change(self):
        now = 1_000_000
        pin = {"sha": "a" * 40}
        tick = {"status": "no-change", "reason": "IDLE_GENERIC_CANDIDATE_NOT_SELECTED_ROUTE",
                "tickCompletedAt": now - 20, "newOrdersAllowed": False}
        guards = {"SHARED_CRYPTO_RISK": {"status": "CURRENT", "sourceSha": "b" * 40},
                  "MARGIN_GUARD": {"status": "CURRENT"}}
        venue = {"schema": "resident-stop-observation/v1", "ok": True, "readOnly": True,
                 "runtimeSha": "b" * 40, "ownerShaByStrategy": {"IDLE": pin["sha"]},
                 "checkedAt": now - 1000, "positions": [], "orphanStops": [],
                 "ordersSent": 0, "cancelsSent": 0, "unprotectedCount": 0}
        pending = {"schema": "disdex-pending-exposure/v1", "accountScope": "ASTER_FUTURES",
                   "updatedAt": now - 3000, "entries": []}

        def observe(status="CURRENT"):
            with patch.object(observation, "pinned_unit", return_value=(pin["sha"], "unit", Path("."))), \
                    patch.object(observation, "observe_process", return_value=({"mainPid": 12}, "group", None)), \
                    patch.object(observation, "inspect_safely", return_value={"status": "GUARD_CONDITIONAL_FRESHNESS"}), \
                    patch.object(Path, "read_bytes", return_value=json.dumps(tick).encode()), \
                    patch.object(observation, "tick_freshness", return_value=status), \
                    patch.object(observation, "read_shared_evidence", side_effect={
                        "resident-stop-observation.json": venue, "pending-exposure.json": pending}.__getitem__):
                row = observation.observe_runner(observation.IDLE_SCOPE, pin, now)
                observation.verify_idle_margin(row, guards, now)
                return row

        row = observe()
        self.assertEqual(row.get("idleEntryGuardDecision"), "NOT_EXERCISED_NO_CANDIDATE")
        self.assertTrue(row["preorderMargin"]["flatObservationVerified"])
        self.assertFalse(row["runnerReportsNewOrdersAllowed"])
        self.assertFalse(observation.margin_alert(row))
        for reason in ("IDLE_R26_POLICY_FILTERED", "IDLE_PER_SYMBOL_COOLDOWN_ACTIVE"):
            with self.subTest(reason=reason), patch.dict(tick, reason=reason):
                self.assertFalse(observation.margin_alert(observe()))
                with patch.dict(venue, positions=[{"protected": True}]):
                    self.assertEqual(observe()["preorderMargin"]["status"], "GUARD_STALE")
                with patch.dict(tick, status="blocked"):
                    self.assertEqual(observe()["preorderMargin"]["status"], "GUARD_STALE")
        for record, changes in (
            (venue, {"positions": [{"protected": True}]}), (venue, {"ok": False}),
            (pending, {"entries": [{"status": "PENDING"}]}),
            (tick, {"status": "blocked"}), (tick, {"reason": "IDLE_OTHER"}),
            (tick, {"reason": "IDLE_ENTRY_BLOCKED:MARGIN_GUARD_NOT_HEALTHY"}),
            (tick, {"tickCompletedAt": now - 90_001}),
        ):
            with self.subTest(changes=changes), patch.dict(record, changes):
                self.assertEqual(observe()["preorderMargin"]["status"], "GUARD_STALE")
        self.assertEqual(observe("TICK_STALE")["preorderMargin"]["status"], "GUARD_STALE")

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

    def test_native_hype_requires_the_boot_plan_and_separate_exact_permit(self):
        canonical = {"sha": "a" * 40}
        native_sha = "b" * 40
        hold = b'{"active":true,"scope":"GLOBAL"}'
        hold_sha = hashlib.sha256(hold).hexdigest()
        permit = {"schema": "disdex-h48-stop8-scoped-order-permit/v2",
                  "approvedSha": native_sha, "scope": observation.HYPE,
                  "policy": "H48_R4_RESIDENT_STOP8", "killSwitchSha256": hold_sha}
        raw = json.dumps(permit).encode()
        path = observation.ETC / "stable4/h48-stop8" / f"{native_sha}.order-enable.json"
        plan = {"schema": "disdex-pinned-boot-restore/v1", "holdSha256": hold_sha,
                "runners": [{"scope": observation.HYPE, "sha": native_sha,
                             "unit": f"disdex-hype-long@{native_sha}.service",
                             "artifacts": [[str(path), hashlib.sha256(raw).hexdigest()]]}]}
        with (patch.object(observation, "trusted_json", return_value=plan),
              patch.object(observation, "trusted_bytes", return_value=raw),
              patch.object(Path, "read_bytes", return_value=hold)):
            self.assertEqual(observation.hype_pin(canonical)["sha"], native_sha)
        with (patch.object(observation, "trusted_json", return_value=plan),
              patch.object(observation, "trusted_bytes", return_value=b" " + raw),
              patch.object(Path, "read_bytes", return_value=hold)):
            with self.assertRaisesRegex(ValueError, "HYPE_NATIVE_PIN_UNVERIFIED"):
                observation.hype_pin(canonical)

    def test_each_preorder_guard_reports_format_time_version_and_runtime_path(self):
        now = 600_000
        env = {observation.MARGIN_STATE_DIR: str(observation.LEGACY_MARGIN_DIR),
               observation.MARGIN_PREORDER_ENABLED: "true"}
        document = {"schemaVersion": 1, "strategyId": "DISDEX_V96_V52_SHARED_MARGIN_GUARD",
                    "mode": "live", "ordersAllowed": True, "stage": "HEALTHY",
                    "checkedAt": now - 20, "pollIntervalMs": 300_000}
        raw = json.dumps(document).encode()
        with patch.object(observation, "read_margin_bytes", return_value=raw) as reader:
            result = observation.observe_preorder_margin("PENGU_V8", env, now)
            self.assertEqual(result["status"], "CURRENT")
            self.assertEqual(result["ageMs"], 20)
            reader.assert_called_once_with(observation.LEGACY_MARGIN_DIR / "guard-live.json")
        with patch.object(observation, "read_margin_bytes", return_value=raw) as reader:
            result = observation.observe_preorder_margin("V12_V4", env, now, v4_entry_snapshot=True)
            self.assertEqual(result["status"], "CURRENT")
            self.assertEqual(result["maximumAgeMs"], 360_000)
            reader.assert_called_once_with(observation.SHARED_MARGIN_DIR / "guard-live.json")
        with patch.object(observation, "read_margin_bytes", return_value=raw + b"\\n") as reader:
            self.assertEqual(observation.observe_preorder_margin("V12_V4", env, now)["status"], "GUARD_JSON_INVALID")
            reader.assert_called_once_with(observation.LEGACY_MARGIN_DIR / "guard-live.json")
        for payload, status in [
            (raw + bytes([92, 110]), "GUARD_JSON_INVALID"),
            (json.dumps({**document, "schemaVersion": 2}).encode(), "GUARD_SCHEMA_OR_IDENTITY_MISMATCH"),
            (json.dumps({**document, "checkedAt": 1}).encode(), "GUARD_STALE"),
            (json.dumps({**document, "checkedAt": now + 1}).encode(), "GUARD_TIME_INVALID"),
            (json.dumps({**document, "ordersAllowed": False}).encode(), "GUARD_RESTRICTS_ENTRY"),
        ]:
            with self.subTest(status=status), patch.object(observation, "read_margin_bytes", return_value=payload):
                self.assertEqual(observation.observe_preorder_margin("PENGU_V8", env, now)["status"], status)
        self.assertEqual(observation.observe_preorder_margin("V52", {
            **env, observation.MARGIN_STATE_FILE: str(observation.SHARED_MARGIN_DIR / "guard-live.json"),
        }, now)["status"], "GUARD_PATH_MISMATCH")

    def test_idle_flat_policy_requires_all_three_reviewed_sources(self):
        release = Path("reviewed-idle-release")
        reviewed = {
            "config/idlePriorityShortRuntime.ts": "109a1138dee5783994282e2d5ea30f83d6ef98b3b732a82582626e58663682f6",
            "lib/idle-priority-short-runner.ts": "7977fa8e2043b86ec6590790dbe4125c30f2963452b8e960bce2371574d438f8",
            "lib/idle-margin-age-policy.ts": "778888e5dbb97a32f55cbd3925f825554a1af697c788b0d160e0356a7182466c",
        }
        with patch.object(observation, "trusted_bytes", side_effect=lambda path: path.relative_to(release).as_posix().encode()), \
                patch.object(observation.hashlib, "sha256", side_effect=lambda data: Mock(hexdigest=lambda: reviewed[data.decode()])):
            self.assertEqual(observation.reviewed_idle_margin_policy(release).get("idle_flat_max_age_ms"), 330_000)
            with patch.dict(reviewed, {"lib/idle-priority-short-runner.ts":
                                      "87bccced16e85b1fbaeb69cf32409fb732de8a3dfa748045225ffbb0fdf6ca2d"}):
                self.assertEqual(observation.reviewed_idle_margin_policy(release).get("idle_flat_max_age_ms"), 330_000)
            with patch.dict(reviewed, {"lib/idle-priority-short-runner.ts":
                                      "58fe9c49252daf303c244dc5edb24b130563b421934698c63e859a30ce251cbc"}):
                self.assertEqual(observation.reviewed_idle_margin_policy(release).get("idle_flat_max_age_ms"), 330_000)
            current = dict(zip(observation.IDLE_HELD_POLICY_PATHS, observation.IDLE_HELD_POLICY_HASHES[0], strict=True))
            self.assertEqual(len(current), 6)
            with patch.dict(reviewed, current):
                self.assertTrue(observation.reviewed_idle_margin_policy(release)["idle_held_policy"])
                for name, digest in reviewed.copy().items():
                    with patch.dict(reviewed, {name: digest[::-1]}):
                        self.assertFalse(observation.reviewed_idle_margin_policy(release).get("idle_held_policy"))
            for name, digest in tuple(reviewed.items()):
                with self.subTest(changed=name), patch.dict(reviewed, {name: digest[::-1]}):
                    self.assertIsNone(observation.reviewed_idle_margin_policy(release).get("idle_flat_max_age_ms"))
        with patch.object(observation, "trusted_bytes", side_effect=ValueError("ROOT_EVIDENCE_UNTRUSTED")):
            self.assertIsNone(observation.reviewed_idle_margin_policy(release).get("idle_flat_max_age_ms"))

    def test_idle_margin_age_between_limits_depends_on_entry_account_context(self):
        now = 700_000
        env = {observation.MARGIN_STATE_DIR: str(observation.SHARED_MARGIN_DIR),
               observation.MARGIN_PREORDER_ENABLED: "true"}
        document = {"schemaVersion": 1, "strategyId": "DISDEX_V96_V52_SHARED_MARGIN_GUARD",
                    "mode": "live", "ordersAllowed": True, "stage": "HEALTHY", "pollIntervalMs": 300_000,
                    "activeManagedPositionCount": 0, "activeManagedPositions": [],
                    "totalOpenOrderInitialMarginUsd": 0, "totalPositionInitialMarginUsd": 0.0}
        for age, expected in ((89_999, "CURRENT"), (90_000, "CURRENT"),
                              (90_001, "GUARD_CONDITIONAL_FRESHNESS"), (330_000, "GUARD_CONDITIONAL_FRESHNESS"),
                              (330_001, "GUARD_STALE")):
            with self.subTest(age=age), patch.object(observation, "read_margin_bytes",
                                                     return_value=json.dumps({**document, "checkedAt": now-age}).encode()):
                result = observation.observe_preorder_margin("IDLE_PRIORITY_SHORT", env, now, idle_flat_max_age_ms=330_000)
                self.assertEqual(result["status"], expected)
                self.assertEqual(result["maximumAgeMs"], 90_000)
                self.assertEqual(result["flatAccountMaximumAgeMs"], 330_000)
        with patch.object(observation, "read_margin_bytes",
                          return_value=json.dumps({**document, "checkedAt": now-135_000}).encode()):
            self.assertEqual(observation.observe_preorder_margin("IDLE_PRIORITY_SHORT", env, now)["status"], "GUARD_STALE")
            self.assertEqual(observation.observe_preorder_margin(observation.IDLE_SCOPE,
                             {**env, observation.IDLE_MARGIN_AGE: "330000"}, now,
                             idle_flat_max_age_ms=330_000)["status"], "GUARD_AGE_LIMIT_UNVERIFIED")
        for changes in ({"activeManagedPositionCount": 1}, {"activeManagedPositions": [{}]},
                        {"totalPositionInitialMarginUsd": 1}, {"totalOpenOrderInitialMarginUsd": 1},
                        {"totalPositionInitialMarginUsd": False}, {"activeManagedPositions": None}):
            with self.subTest(changes=changes), patch.object(observation, "read_margin_bytes",
                    return_value=json.dumps({**document, **changes, "checkedAt": now-90_001}).encode()):
                self.assertEqual(observation.observe_preorder_margin(observation.IDLE_SCOPE, env, now,
                                 idle_flat_max_age_ms=330_000)["status"], "GUARD_STALE")
        with patch.object(observation, "read_margin_bytes",
                          return_value=json.dumps({**document, "checkedAt": now-135_000, "ordersAllowed": False}).encode()):
            self.assertEqual(observation.observe_preorder_margin("IDLE_PRIORITY_SHORT", env, now,
                             idle_flat_max_age_ms=330_000)["status"], "GUARD_RESTRICTS_ENTRY")

    def test_delayed_held_guard_requires_native_checks_and_warns(self):
        env = {observation.MARGIN_STATE_DIR: str(observation.SHARED_MARGIN_DIR),
               observation.MARGIN_PREORDER_ENABLED: "true"}
        guard = {"schemaVersion": 1, "strategyId": "DISDEX_V96_V52_SHARED_MARGIN_GUARD",
                 "mode": "live", "ordersAllowed": True, "stage": "HEALTHY", "pollIntervalMs": 60_000,
                 "activeManagedPositionCount": 1, "activeManagedPositions": [{"symbol": "ABC"}]}
        delayed = "GUARD_DELAYED_NATIVE_CHECKS_REQUIRED"
        for age, reviewed, changes, status in (
                (90_000, True, {}, "CURRENT"), (90_001, True, {}, delayed), (180_000, True, {}, delayed),
                (180_001, True, {}, "GUARD_STALE"), (90_001, False, {}, "GUARD_STALE"),
                (90_001, True, {"pollIntervalMs": 300_000}, "GUARD_STALE"),
                (90_001, True, {"activeManagedPositionCount": 0}, "GUARD_STALE"),
                (90_001, True, {"ordersAllowed": False}, "GUARD_RESTRICTS_ENTRY")):
            raw = json.dumps({**guard, **changes, "checkedAt": 700_000-age}).encode()
            with self.subTest(age=age, reviewed=reviewed, changes=changes), patch.object(
                    observation, "read_margin_bytes", return_value=raw):
                margin = observation.observe_preorder_margin(observation.IDLE_SCOPE, env, 700_000,
                                                            idle_held_policy=reviewed)
                self.assertEqual(margin["status"], status)
                self.assertEqual(observation.margin_alert({"status": "CURRENT", "preorderMargin": margin}),
                                 status != "CURRENT")

    def test_only_current_flat_evidence_can_qualify_idle_observation(self):
        now = 1_000_000
        idle = {"sourceSha": "a"*40, "status": "CURRENT", "tickCompletedAt": now-1,
                "idleEntryGuardDecision": "NOT_EXERCISED_NO_CANDIDATE"}
        guards = {"SHARED_CRYPTO_RISK": {"sourceSha": "b"*40, "status": "CURRENT"},
                  "MARGIN_GUARD": {"status": "CURRENT"}}
        venue = {"schema": "resident-stop-observation/v1", "ok": True, "readOnly": True,
                 "runtimeSha": "b"*40, "ownerShaByStrategy": {"IDLE": "a"*40},
                 "checkedAt": now-90_000, "positions": [], "orphanStops": [],
                 "ordersSent": 0, "cancelsSent": 0, "unprotectedCount": 0}
        registry = {"schema": "disdex-pending-exposure/v1", "accountScope": "ASTER_FUTURES",
                    "updatedAt": now-330_000, "entries": [{"status": "RELEASED"}]}
        def check(expected):
            row = {**idle, "preorderMargin": {"status": "GUARD_CONDITIONAL_FRESHNESS"}}
            observation.verify_idle_margin(row, guards, now)
            self.assertEqual(row["preorderMargin"]["status"],
                             "GUARD_CONDITIONAL_FRESHNESS" if expected else "GUARD_STALE")
            self.assertEqual(observation.margin_alert(row), not expected)

        with patch.object(observation, "read_shared_evidence", side_effect={
                "resident-stop-observation.json": venue, "pending-exposure.json": registry}.__getitem__):
            check(True)
            for record, changes in (
                (venue, {"positions": [{"protected": True}]}), (venue, {"positions": None}),
                (venue, {"orphanStops": [{}]}), (venue, {"runtimeSha": "c"*40}),
                (venue, {"ownerShaByStrategy": {}}), (venue, {"ok": False}), (venue, {"readOnly": False}),
                (venue, {"checkedAt": now-90_001}), (venue, {"checkedAt": now+1}),
                (registry, {"entries": None}), (registry, {"accountScope": "other"}),
                (registry, {"updatedAt": now-330_001}), (registry, {"updatedAt": now+1}),
                (idle, {"tickCompletedAt": now-90_001}), (idle, {"status": "TICK_STALE"}),
                (idle, {"idleEntryGuardDecision": "MARGIN_GUARD_REJECTED"}),
                (idle, {"idleEntryGuardDecision": None}),
                (guards["SHARED_CRYPTO_RISK"], {"status": "PROCESS_NOT_RUNNING"}),
                (guards["MARGIN_GUARD"], {"status": "PROCESS_NOT_RUNNING"}),
            ):
                with self.subTest(changes=changes), patch.dict(record, changes):
                    check(False)
            for status in ("PENDING", "SUBMITTED", "UNKNOWN", None):
                with self.subTest(status=status), patch.dict(registry, {"entries": [{"status": status}]}):
                    check(False)
        for exc in (FileNotFoundError, ValueError, PermissionError):
            with patch.object(observation, "read_shared_evidence", side_effect=exc):
                check(False)

    def test_full_report_keeps_the_alert_for_exposure_and_preserves_other_runners(self):
        pins = {"schema": "disdex-runner-pin-manifest/v1", "target": "professional-dismanager.net",
                "runners": {key: {} for key in (*observation.RUNNERS, *observation.GUARDS)}}

        def runner(key, pin, now):
            if key == observation.IDLE_SCOPE:
                return {"status": "CURRENT", "runnerReportsNewOrdersAllowed": False,
                        "idleEntryGuardDecision": "NOT_EXERCISED_NO_CANDIDATE",
                        "preorderMargin": {"status": "GUARD_CONDITIONAL_FRESHNESS", "maximumAgeMs": 90_000}}
            return {"status": "CURRENT", "preorderMargin": {"status": "CURRENT"}}

        for flat in (True, False):
            with (self.subTest(flat=flat), patch.object(observation, "trusted_json", return_value=pins),
                  patch.object(Path, "read_bytes", return_value=b'{"active":true,"scope":"GLOBAL"}'),
                  patch.object(observation, "observe_runner", side_effect=runner),
                  patch.object(observation, "observe_guard", return_value={"status": "CURRENT"}),
                  patch.object(observation, "idle_observed_flat", return_value=flat) as proof):
                snapshot = observation.observe()
                proof.assert_called_once()
                self.assertEqual(snapshot["preorderMarginAlertCount"], 0 if flat else 1)
                self.assertEqual(snapshot["alertCount"], 0)
                self.assertTrue(snapshot["readOnly"])
                self.assertTrue(all(value == 0 for value in snapshot["tradingEffects"].values()))
                idle = snapshot["runners"].pop(observation.IDLE_SCOPE)
                self.assertIs(idle["runnerReportsNewOrdersAllowed"], False)
                self.assertEqual(idle["preorderMargin"]["maximumAgeMs"], 90_000)
                self.assertEqual(len(snapshot["runners"]), 6)
                for peer in snapshot["runners"].values():
                    self.assertEqual(peer["preorderMargin"], {"status": "CURRENT"})

    def test_idle_conditional_guard_is_informational_only_for_verified_no_candidate(self):
        conditional = {"status": "GUARD_CONDITIONAL_FRESHNESS"}
        self.assertTrue(observation.margin_alert({"status": "CURRENT", "preorderMargin": conditional,
                                                 "idleEntryGuardDecision": "NOT_EXERCISED_NO_CANDIDATE"}))
        conditional["flatObservationVerified"] = True
        self.assertFalse(observation.margin_alert({"status": "CURRENT", "preorderMargin": conditional,
                                                  "idleEntryGuardDecision": "NOT_EXERCISED_NO_CANDIDATE"}))
        self.assertTrue(observation.margin_alert({"status": "CURRENT", "preorderMargin": conditional,
                                                 "idleEntryGuardDecision": "MARGIN_GUARD_REJECTED"}))
        self.assertTrue(observation.margin_alert({"status": "TICK_STALE", "preorderMargin": conditional,
                                                 "idleEntryGuardDecision": "NOT_EXERCISED_NO_CANDIDATE"}))
        self.assertTrue(observation.margin_alert({"status": "CURRENT", "preorderMargin": {"status": "GUARD_STALE"},
                                                 "idleEntryGuardDecision": "NOT_EXERCISED_NO_CANDIDATE"}))


if __name__ == "__main__":
    unittest.main()
