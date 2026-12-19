import json
from pathlib import Path
import sys
import types
import unittest
from unittest.mock import patch

if sys.platform == "win32":
    sys.modules.setdefault("fcntl", types.SimpleNamespace(LOCK_EX=2, LOCK_SH=1, LOCK_NB=4, LOCK_UN=8))

import disdex_q102_guard_cutover as cutover

gate = cutover.gate
SCOPE = cutover.SCOPE
OLD = cutover.PREVIOUS
NEW = cutover.SOURCE
NOW = 1_796_830_000_000
EXPIRY = NOW + 864_000_000
DIGEST = "ab" * 32


class Q102GuardCutoverTest(unittest.TestCase):
    def test_fet_timeout_cutover_requires_the_exact_fet_and_v4_releases(self):
        plan = {
            "schema": cutover.FET_TIMEOUT_SCHEMA, "scope": cutover.FET_SCOPE,
            "previousSourceSha": NEW, "sourceSha": cutover.FET_TIMEOUT_SOURCE,
            "killSwitchSha256": cutover.HOLD, "ordersEnabled": True,
            "bootSha256": DIGEST, "pinsSha256": DIGEST, "currentPlanSha256": DIGEST,
            "childPlanSha256": DIGEST, "executorsSha256": {},
        }
        cutover.validate_plan(plan)
        self.assertEqual(cutover.companion_v4(plan), cutover.FET_TIMEOUT_V4)
        self.assertEqual(cutover.companion_v4({"schema": "disdex-fet-peer-margin-guard/v1"}), cutover.V4)
        for change in ({"previousSourceSha": OLD}, {"sourceSha": NEW}, {"scope": SCOPE}, {"ordersEnabled": False}):
            with self.assertRaisesRegex(ValueError, "Q102_GUARD_EXACT_PLAN_REQUIRED"):
                cutover.validate_plan({**plan, **change})

    def test_fet_timeout_cutover_reads_only_the_verified_new_runner_source(self):
        with (patch.object(gate, "read_json", return_value=({}, b"")),
              patch.object(gate, "_validate_flat_fet_state_for_lineage") as lineage,
              patch.object(cutover, "immutable_bytes") as immutable):
            cutover.verify_flat_fet(cutover.FET_TIMEOUT_SOURCE, NEW)
        lineage.assert_called_once_with({}, from_sha=NEW, to_sha=cutover.FET_TIMEOUT_SOURCE)
        immutable.assert_any_call(
            gate.RELEASE_ROOT / cutover.FET_TIMEOUT_SOURCE / "lib/fet-brk48-live-runner.ts",
            release_digest=cutover.FET_TIMEOUT_RUNNER_DIGEST,
        )

    def test_idle_review_migration_clears_only_proven_market_flag(self):
        evidence = {"schema": "disdex-idle-priority-state/v2", "runtimeSha": OLD, "positions": [],
                    "pending": None, "manualReview": "IDLE_RUNNER_FAIL_CLOSED:IDLE_VOLUME_MEDIAN_INVALID",
                    "updatedAt": 1, "lastAcceptedBySymbol": {"TAOUSDT": 44},
                    "failures": [{"message": "archived cause", "occurredAt": 1}]}
        def proof(state, change_digest=False):
            raw = gate.canonical(state)
            meta = {"uid": 1000, "gid": 1000, "mode": 384, "sha256": gate.sha256(raw)}
            plan = {"idleVolumeStateSha256": "f" * 64 if change_digest else meta["sha256"]}
            with patch.object(cutover, "read_known_file", return_value=(meta, raw)):
                return cutover.idle_volume_review_recovery(plan)
        _, _, corrected = proof(evidence)
        self.assertEqual(json.loads(corrected), {**evidence, "manualReview": None})
        for update in ({"positions": [{"symbol": "TAOUSDT"}]}, {"pending": {"symbol": "TAOUSDT"}},
                       {"manualReview": "UNKNOWN_EXECUTION"}, {"pendingOrder": {"symbol": "TAOUSDT"}}):
            with self.assertRaises(ValueError):
                proof({**evidence, **update})
        with self.assertRaises(ValueError):
            proof(evidence, change_digest=True)

    def test_distinguishes_mutable_root_current_plan_from_immutable_boot_plan(self):
        current = cutover.current_plan.CURRENT_PLAN
        boot = cutover.BOOT_PATH
        meta = {"uid": 0, "gid": 0, "mode": 0o600}
        with patch.object(cutover, "read_known_file", return_value=(meta, b"{}")):
            self.assertEqual(cutover.read_plan_artifact(current), (meta, b"{}"))
            with self.assertRaisesRegex(ValueError, "Q102_GUARD_ROOT_PLAN_METADATA_CHANGED"):
                cutover.read_plan_artifact(boot)
        immutable = {**meta, "mode": 0o444}
        with patch.object(cutover, "read_known_file", return_value=(immutable, b"{}")):
            self.assertEqual(cutover.read_plan_artifact(boot), (immutable, b"{}"))
            with self.assertRaisesRegex(ValueError, "Q102_GUARD_ROOT_PLAN_METADATA_CHANGED"):
                cutover.read_plan_artifact(current)
        with patch.object(cutover, "read_known_file", return_value=({**meta, "gid": 1000}, b"{}")):
            with self.assertRaisesRegex(ValueError, "Q102_GUARD_ROOT_PLAN_METADATA_CHANGED"):
                cutover.read_plan_artifact(current)

    def test_scope_preserves_peer_pins_and_previous_effective_expiry(self):
        rows = []
        for scope in cutover.boot.TAGS:
            unit = "disdex-test-" + scope.lower().replace("_", "-") + "@"
            source = OLD if scope == SCOPE else "1" * 40
            unit += source + ".service"
            paths = []
            if scope == SCOPE:
                paths = [["/tmp/old.order-enable.json", "2" * 64], ["/tmp/old.active.json", "3" * 64]]
            rows.append({"scope": scope, "sha": source, "unit": unit, "pin": [source, unit], "artifacts": paths})
        boot = {"schema": "disdex-pinned-boot-restore/v1", "runners": rows, "safety": []}
        old_runtime = gate.canonical({"schema": "disdex-unified-deployment-plan/v2", "ordersEnabled": False,
                                      "runners": {row["scope"]: row["sha"] for row in rows}})
        old_pins = gate.canonical({"runners": {row["scope"]: {"sha": row["sha"], "serviceUnit": row["unit"]}
                                               for row in rows}})
        current = {cutover.current_plan.CURRENT_PLAN: old_runtime, cutover.boot.PINS: old_pins}
        prior = cutover.source_row(rows, SCOPE)
        permit = {"approvalId": cutover.BUNDLE_GOAL, "approvedSha": OLD, "ordersEnabled": True,
                  "bundleActivationPlanSha256": "5" * 64, "runner": SCOPE, "scope": SCOPE,
                  "expiresAt": EXPIRY + 120_000}
        marker = {"approvalId": cutover.BUNDLE_GOAL, "executionPlanSha256": "5" * 64, "expiresAt": EXPIRY,
                  "schema": "disdex-runner-bundle-activation/v1", "operator": "disdex-runner-bundle-order-enable",
                  "scope": gate.BUNDLE_SCOPE, "active": True, "issuedAt": NOW - 600_000,
                  "killSwitchSha256": cutover.HOLD,
                  "runners": [{"runner": scope, "sourceSha": row["sha"], "planSha256": "8" * 64}
                              for row in rows if (scope := row["scope"]) in gate.RUNNER_SPECS]}
        new_unit = prior["unit"].replace(OLD, NEW)
        rendered = {cutover.unit_plan.SYSTEMD / new_unit: b"reviewed unit"}
        hold = {"action": "HOLD_PROTECTED", "scope": "GLOBAL", "active": True,
                "operator": gate.HOLD_OPERATOR, "strategyId": gate.HOLD_STRATEGY, "reason": gate.HOLD_REASON}
        plan = {"scope": SCOPE, "sourceSha": NEW, "previousSourceSha": OLD, "childPlanSha256": "6" * 64, "currentPlanSha256": gate.sha256(old_runtime)}
        with (
            patch.object(cutover, "coherent_baseline", return_value=(current, boot, prior, {})),
            patch.object(cutover.boot, "read_obj", side_effect=[permit, marker]),
            patch.object(gate, "_read_hold_for_source", return_value=(hold, b"", cutover.HOLD)),
            patch.object(cutover.authority, "candidate_authority_source", return_value=b"immutable bytes"),
            patch.object(gate, "build_common_kill_switch_overlay", return_value=b"common overlay"),
            patch.object(gate, "build_v96_kill_switch_overlay", return_value=b"risk overlay"),
            patch.object(cutover.unit_plan, "render_unit_layout", return_value=({SCOPE: (NEW, new_unit)}, rendered, {})),
        ):
            result = cutover.compile_scope(plan, DIGEST, now=NOW, nonce_digest="9" * 64)
        actual = json.loads(result["artifacts"][result["permitPath"]])
        self.assertEqual(actual["expiresAt"], EXPIRY)
        self.assertEqual(actual["approvedSha"], NEW)
        self.assertEqual(actual["bundleActivationPlanSha256"], DIGEST)
        self.assertEqual(json.loads(result["marker"])["expiresAt"], EXPIRY)
        self.assertEqual([r for r in result["after"]["runners"] if r["scope"] != SCOPE],
                         [r for r in rows if r["scope"] != SCOPE])
        self.assertEqual(json.loads(result["runtime"])["runners"][SCOPE], NEW)
        self.assertIs(json.loads(result["runtime"])["ordersEnabled"], False)

    def test_preflight_rejects_an_existing_target_before_exchange_reads(self):
        with (
            patch.object(cutover, "compile_scope", return_value={
                "artifacts": {}, "units": {}, "markerPath": Path(__file__),
            }),
            patch.object(gate, "_safe_flat_get") as venue,
        ):
            with self.assertRaisesRegex(ValueError, "Q102_GUARD_TARGET_ALREADY_CONFIGURED"):
                cutover.immutable_stage_for_q102({"scope": SCOPE, "sourceSha": NEW}, DIGEST)
        venue.assert_not_called()

    def test_v52_static_residue_is_reused_only_for_the_inactive_exact_target(self):
        scope = cutover.v52.SCOPE
        loc = gate._permit_locations(scope, NEW)
        artifact = loc["permit_module"]
        files = {artifact: b"verified static module"}
        compiled = {"artifacts": {**files, loc["permit"]: b"new permit"}, "units": {},
                    "markerPath": Path("/test/new.active.json"),
                    "targets": {scope: (NEW, "v52-successor.service")}}
        with (patch.object(Path, "exists", autospec=True, side_effect=lambda path: path in files),
              patch.object(Path, "is_symlink", return_value=False),
              patch.object(Path, "read_bytes", autospec=True, side_effect=files.__getitem__),
              patch.object(gate, "trusted_dir") as directory,
              patch.object(gate, "root_immutable") as immutable,
              patch.object(cutover.boot, "run_state",
                           return_value={"ActiveState": "inactive", "MainPID": "0"}) as status):
            self.assertEqual(cutover.validate_target_artifacts(scope, NEW, compiled), {artifact})
            directory.assert_called_once_with(artifact.parent)
            immutable.assert_called_once_with(artifact, mode=0o444)
            status.assert_called_once_with("v52-successor.service")
            with self.assertRaisesRegex(ValueError, "Q102_GUARD_TARGET_ALREADY_CONFIGURED"):
                cutover.validate_target_artifacts(SCOPE, NEW, compiled)
            status.return_value = {"ActiveState": "active", "MainPID": "52"}
            with self.assertRaisesRegex(ValueError, "V52_GUARD_PREPARED_UNIT_RUNNING"):
                cutover.validate_target_artifacts(scope, NEW, compiled)
            status.return_value = {"ActiveState": "inactive", "MainPID": "0"}
            files[artifact] = b"changed"
            with self.assertRaisesRegex(ValueError, "V52_GUARD_PREPARED_ARTIFACT_CHANGED"):
                cutover.validate_target_artifacts(scope, NEW, compiled)
            files[artifact] = b"verified static module"
            files[loc["permit"]] = b"new permit"
            with self.assertRaisesRegex(ValueError, "Q102_GUARD_TARGET_ALREADY_CONFIGURED"):
                cutover.validate_target_artifacts(scope, NEW, compiled)

    def test_v52_last_environment_file_overrides_the_legacy_guard_before_shell_exec(self):
        scope = cutover.v52.SCOPE
        locations = gate._permit_locations(scope, NEW)
        raw = cutover.scope_launch_environment(scope, NEW, DIGEST, locations["permit"])
        assignments = raw.decode("ascii").splitlines()
        for expected in gate.CANONICAL_MARGIN_GUARD_ENV:
            key = expected.split("=", 1)[0]
            self.assertEqual([value for value in assignments if value.startswith(key + "=")], [expected])
        self.assertIn("DISDEX_RUNNER_ORDER_PERMIT_PATH=" + str(locations["permit"]), assignments)
        self.assertIn("DISDEX_RUNNER_ORDER_PLAN_SHA256=" + DIGEST, assignments)
        peer = cutover.scope_launch_environment(SCOPE, NEW, DIGEST, gate._permit_locations(SCOPE, NEW)["permit"])
        self.assertNotIn(b"DISDEX_V96_V52_MARGIN_GUARD_STATE_DIR=", peer)

    def test_fet_last_environment_file_also_pins_the_shared_guard(self):
        scope = cutover.FET_SCOPE
        paths = gate._permit_locations(scope, NEW)
        raw = cutover.scope_launch_environment(scope, NEW, DIGEST, paths["permit"])
        for assignment in gate.CANONICAL_MARGIN_GUARD_ENV:
            self.assertIn(assignment.encode(), raw.splitlines())

    def test_preflight_rejects_pending_or_owned_position_before_exchange_reads(self):
        with (
            patch.object(cutover, "compile_scope", return_value={
                "artifacts": {}, "units": {}, "markerPath": Path(__file__).with_suffix(".absent"),
            }),
            patch.object(gate, "_validate_candidate_source_for_readiness"),
            patch.object(cutover.lineage, "read_flat_q102",
                         side_effect=ValueError("CAPACITY_Q102_PREDECESSOR_NOT_FLAT")),
            patch.object(gate, "_safe_flat_get") as venue,
        ):
            with self.assertRaisesRegex(ValueError, "CAPACITY_Q102_PREDECESSOR_NOT_FLAT"):
                cutover.immutable_stage_for_q102({"scope": SCOPE, "sourceSha": NEW}, DIGEST)
        venue.assert_not_called()


if __name__ == "__main__":
    unittest.main()
