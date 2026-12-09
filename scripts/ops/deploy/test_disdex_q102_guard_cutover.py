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
        plan = {"childPlanSha256": "6" * 64, "currentPlanSha256": gate.sha256(old_runtime)}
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

    def test_execute_acquires_lease_from_the_active_v4_release(self):
        row = {"scope": SCOPE, "unit": "disdex-test-q102@old.service", "artifacts": []}
        before = {"runners": [row]}
        config = {"before": before, "after": before, "states": {},
                  "markerPath": Path("/unused/target.active.json")}
        observed = []

        def enter_swap(_cohort, lease, **_steps):
            with lease() as acquired:
                observed.append(acquired)
            return {"status": "tested"}

        class Lease:
            def __enter__(self):
                return self

            def __exit__(self, *_):
                pass

        lease = Lease()
        with (
            patch.object(cutover.Path, "mkdir"),
            patch.object(cutover.gate, "trusted_dir"),
            patch.object(cutover, "compile_scope", return_value=config),
            patch.object(cutover, "RunnerCohort"),
            patch.object(cutover, "account_lease", return_value=lease) as account,
            patch.object(cutover, "switch_runner_cohort", side_effect=enter_swap),
        ):
            self.assertEqual(cutover.execute({}, DIGEST, "123", {"nonce": "test"}, None, -1),
                             {"status": "tested"})
        account.assert_called_once_with(cutover.V4, "123")
        self.assertEqual(observed, [lease])

    def test_preflight_rejects_an_existing_target_before_exchange_reads(self):
        with (
            patch.object(cutover, "compile_scope", return_value={
                "artifacts": {}, "units": {}, "markerPath": Path(__file__),
            }),
            patch.object(gate, "_safe_flat_get") as venue,
        ):
            with self.assertRaisesRegex(ValueError, "Q102_GUARD_TARGET_ALREADY_CONFIGURED"):
                cutover.immutable_stage_for_q102({}, DIGEST)
        venue.assert_not_called()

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
                cutover.immutable_stage_for_q102({}, DIGEST)
        venue.assert_not_called()


if __name__ == "__main__":
    unittest.main()
