import json
from pathlib import Path
import unittest
from unittest.mock import patch

import disdex_q102_guard_cutover as cutover
import disdex_runner_scoped_order_enable as gate


class IdleTiaEntryPauseCutoverTests(unittest.TestCase):
    def test_plan_binds_pause_role_and_predecessor(self):
        path = Path(__file__).resolve().parents[3] / "docs/implementation/idle-tia-entry-pause/plan.json"
        plan = json.loads(path.read_bytes())
        cutover.validate_plan(plan)
        for key, replacement in (
            ("scope", "V52"), ("entryPausedSymbol", "TAOUSDT"),
            ("previousSourceSha", "1" * 40), ("v4SourceSha", "2" * 40),
        ):
            with self.subTest(key=key), self.assertRaises(ValueError):
                cutover.validate_plan({**plan, key: replacement})

    def test_warmup_requires_new_non_tia_decisions_in_each_tick(self):
        source = gate.IDLE_TIA_PAUSE_SOURCE_SHA
        meta = {"uid": 1000, "gid": 1000, "mode": 0o600}
        data = {
            "schema": "disdex-idle-priority-decision-details/v1",
            "runtimeSha": source, "updatedAt": 1500,
            "symbols": [{"symbol": symbol} for symbol in sorted(cutover.IDLE_TIA_PAUSE_ENTRY_SYMBOLS)],
        }
        for record, expected in (
            (data, True), ({**data, "updatedAt": 1000}, False),
            ({**data, "updatedAt": 2100}, False),
            ({**data, "runtimeSha": gate.IDLE_VOLUME_SOURCE_SHA}, False),
            ({**data, "symbols": data["symbols"] + [{"symbol": "TIAUSDT"}]}, False),
            ({**data, "symbols": data["symbols"][1:]}, False),
        ):
            with self.subTest(record=record), patch.object(
                cutover, "read_known_file", return_value=(meta, json.dumps(record).encode()),
            ):
                self.assertIs(cutover.idle_tia_pause_decision_ready(source, 2000, 1000), expected)



    def test_review_clear_requires_exact_flat_idle_state(self):
        plan_path = Path(__file__).resolve().parents[3] / "docs/implementation/idle-tia-entry-pause/plan.json"
        plan = json.loads(plan_path.read_bytes())
        local = {"schema": "disdex-idle-priority-state/v2", "runtimeSha": plan["previousSourceSha"],
                 "positions": [], "pending": None, "manualReview": cutover.IDLE_Q102_PROVEN_REVIEW,
                 "lastAcceptedBySymbol": {"RENDERUSDT": 30}, "failures": [], "updatedAt": 50}
        meta = {"uid": 1000, "gid": 1000, "mode": 0o600, "sha256": plan["idleVolumeStateSha256"]}
        with patch.object(cutover, "read_known_file", return_value=(meta, json.dumps(local).encode())):
            _, _, recovered = cutover.idle_volume_review_recovery(plan)
        self.assertEqual(json.loads(recovered), {**local, "manualReview": None})
        for bad in ({"manualReview": "OTHER_REVIEW"}, {"positions": [{"symbol": "RENDERUSDT"}]},
                    {"pending": {"symbol": "RENDERUSDT"}}, {"runtimeSha": "0" * 40}):
            with self.subTest(bad=bad), self.assertRaises(ValueError), patch.object(
                cutover, "read_known_file", return_value=(meta, json.dumps({**local, **bad}).encode()),
            ):
                cutover.idle_volume_review_recovery(plan)

if __name__ == "__main__":
    unittest.main()
