import json
import sys
import types
import unittest
from unittest.mock import patch

if sys.platform == "win32":
    sys.modules.setdefault("fcntl", types.SimpleNamespace(LOCK_EX=2, LOCK_SH=1, LOCK_NB=4, LOCK_UN=8))

import disdex_q102_guard_cutover as cutover
import disdex_v52_guard_prepared_cutover as v52


class V52GuardRecoveryTest(unittest.TestCase):
    state = {
        "schemaVersion": 3, "strategyId": v52.STRATEGY, "runtimeCommitSha": cutover.PREVIOUS,
        "mode": "live", "positions": {}, "pendingOrder": None,
    }
    meta = {"uid": 1000, "gid": 1000, "mode": 0o600}

    def test_state_is_read_only_and_bound_to_runtime(self):
        with patch.object(v52, "read_known_file", return_value=(self.meta, json.dumps(self.state))) as read:
            self.assertEqual(v52.read_flat_state(cutover.PREVIOUS), self.state)
            with self.assertRaisesRegex(ValueError, "V52_GUARD_STATE_IDENTITY_CHANGED"):
                v52.read_flat_state(cutover.SOURCE)
        self.assertEqual(read.call_args.args, (v52.STATE, 1000))

    def test_existing_position_pending_review_or_untrusted_state_prevents_replacement(self):
        for change in ({"positions": {"X": {}}}, {"positions": None}, {"pendingOrder": {"id": "test"}},
                       {"operatorReviewRequired": True}):
            with self.subTest(change=change):
                raw = json.dumps({**self.state, **change})
                with patch.object(v52, "read_known_file", return_value=(self.meta, raw)):
                    with self.assertRaisesRegex(ValueError, "V52_GUARD_STATE_NOT_FLAT"):
                        v52.read_flat_state(cutover.PREVIOUS)
        with patch.object(v52, "read_known_file", return_value=({**self.meta, "mode": 0o644}, "{}")):
            with self.assertRaisesRegex(ValueError, "V52_GUARD_STATE_UNTRUSTED"):
                v52.read_flat_state(cutover.PREVIOUS)

    def test_candidate_sandboxes_are_separate(self):
        inputs = {"releases": {"peers": {"sha": cutover.SOURCE}}}
        for name in ("fet", "idle"):
            with self.subTest(scope=name):
                self.assertEqual(cutover.unit_plan.runtime_namespace_directories({**inputs, "namespaceScopes": [name]}),
                                 {cutover.unit_plan.MONITOR_ROOT / cutover.SOURCE / name})
        with self.assertRaisesRegex(ValueError, "CAPACITY_NAMESPACE_SCOPE_NOT_APPROVED"):
            cutover.unit_plan.runtime_namespace_directories({**inputs, "namespaceScopes": ["pengu"]})

    def test_new_scope_binds_successor_and_current_v4_without_changing_old_modes(self):
        plan = {
            "schema": cutover.V52_CAPITAL_SCHEMA,
            "scope": v52.SCOPE,
            "previousSourceSha": cutover.V52_CAPITAL_PREVIOUS,
            "sourceSha": cutover.V52_CAPITAL_SOURCE,
            "killSwitchSha256": cutover.HOLD,
            "ordersEnabled": True,
            "bootSha256": "a" * 64,
            "pinsSha256": "b" * 64,
            "currentPlanSha256": "c" * 64,
            "executorsSha256": {},
        }
        plan["childPlanSha256"] = cutover.v52_capital_child_plan(plan)
        cutover.validate_plan(plan)
        self.assertEqual(cutover.companion_source(plan), cutover.V52_CAPITAL_V4_COMPANION)
        self.assertEqual(cutover.companion_source({"schema": "disdex-v52-peer-margin-guard/v1"}), cutover.V4)
        for changed in ({"previousSourceSha": cutover.PREVIOUS}, {"childPlanSha256": "0" * 64}, {"scope": "QUALITY102_CAUSAL_V1"}):
            with self.assertRaises(ValueError):
                cutover.validate_plan({**plan, **changed})

    def test_capital_must_recover_before_publishing_order_authority(self):
        now = 1_797_248_100_000
        latch = {"failClosed": False, "tripped": False, "lastCheckedAt": now - 2000,
                 "strategyStartCapitalUsd": 100.0, "lossLimitUsd": 3.5}
        v52.verify_recovered_capital({"v52StrategyDailyLossLatch": latch}, now - 20_000, now)
        for changed in ({"failClosed": True}, {"tripped": True}, {"lastCheckedAt": now - 60_000},
                        {"lossLimitUsd": 3.6}):
            with self.assertRaises(ValueError):
                v52.verify_recovered_capital({"v52StrategyDailyLossLatch": {**latch, **changed}},
                                            now - 20_000, now)

    def test_legacy_writer_blocks_the_scoped_repair(self):
        with patch.object(v52.subprocess, "check_output", return_value="disdex-v12-v52-margin-guard@sha.service loaded active running\n"):
            v52.require_legacy_writers_quiescent()
        with patch.object(v52.subprocess, "check_output", return_value="disdex-crypto-v96.service loaded active running\n"):
            with self.assertRaisesRegex(ValueError, "V52_LEGACY_V96_WRITER_NOT_QUIESCENT"):
                v52.require_legacy_writers_quiescent()


if __name__ == "__main__":
    unittest.main()
