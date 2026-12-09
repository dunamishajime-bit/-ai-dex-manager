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


if __name__ == "__main__":
    unittest.main()
