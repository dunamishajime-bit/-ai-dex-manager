from contextlib import ExitStack
import copy
import json
import unittest
from unittest.mock import patch

from disdex_aster_capacity_runner_swap import RunnerCohort, switch_runner_cohort
import disdex_q102_guard_cutover as guard
import disdex_q102_qaon7_cutover as qaon7
import disdex_runner_scoped_order_enable as gate
import disdex_stable4_pinned_boot_restore as boot


class Qaon7CutoverTests(unittest.TestCase):
    def test_fet_rebind_changes_only_the_effective_q102_owner_pin(self):
        sha = qaon7.FET_SHA
        prior = qaon7.PREVIOUS
        target = qaon7.SOURCE
        unit = f"disdex-fet-brk48@{sha}.service"
        old = (
            f"[Service]\nEnvironment=DISDEX_Q102_RUNTIME_SHA={prior}\n"
            f"ExecStart=\nExecStart=/bin/sh -ec 'export DISDEX_RUNTIME_SHA={sha} DISDEX_Q102_RUNTIME_SHA={prior}; "
            f"exec {(gate.RELEASE_ROOT / sha).as_posix()}/node_modules/.bin/tsx scripts/disdex-fet-brk48-live-runner.ts --daemon'\n"
        ).encode()
        row = {"scope": qaon7.FET, "sha": sha, "unit": unit, "pin": [sha, unit], "artifacts": []}
        path = qaon7.fet_pin_dropin(row)
        row["artifacts"] = [[path.as_posix(), gate.sha256(old)], ["/etc/disdex/same-permit.json", "0" * 64]]
        updated, successor = qaon7.plan_fet_rebind(row, old, target)
        self.assertEqual(updated, old.replace(prior.encode(), target.encode()))
        self.assertEqual(successor["sha"], sha)
        self.assertEqual(successor["unit"], unit)
        self.assertEqual(successor["artifacts"][1], row["artifacts"][1])
        with self.assertRaisesRegex(Exception, "QAON7_FET_EXISTING_OWNER_PIN_CHANGED"):
            qaon7.plan_fet_rebind(row, old.replace(prior.encode(), b"0" * 40), target)

    def test_preflight_validates_fet_ledger_against_its_own_immutable_source(self):
        plan = {"schema": qaon7.SCHEMA, "scope": qaon7.Q102, "sourceSha": qaon7.SOURCE, "issuedEntrySources": {}}
        candidate = {"states": {qaon7.FET: {"MainPID": "123"}}}
        state = {"schema": "fet-brk48-residual-state/v1", "strategyId": qaon7.FET,
                 "runtimeCommitSha": qaon7.FET_SHA, "pending": None,
                 "manualReview": None, "position": None, "activePositions": []}

        def state_bytes():
            raw = json.dumps(state).encode()
            return {"uid": 1000, "gid": 1000, "mode": 0o600, "sha256": gate.sha256(raw)}, raw

        with ExitStack() as fixtures:
            fixtures.enter_context(patch.object(guard, "compile_scope", return_value=candidate))
            for name in ("validate_target_artifacts", "verify_scope_namespace"):
                fixtures.enter_context(patch.object(guard, name))
            fixtures.enter_context(patch.object(guard.lineage, "read_flat_q102"))
            fixtures.enter_context(patch.object(qaon7, "verify_fet_owner_process"))
            fixtures.enter_context(patch.object(qaon7, "verify_runtime_history", return_value={"AVAXUSDT": 4544, "BTCUSDT": 4544}))
            fixtures.enter_context(patch.object(qaon7, "verify_preserved_entry_state"))
            fixtures.enter_context(patch.object(qaon7, "verify_issued_entry_sources"))
            for name in ("_validate_candidate_source_for_readiness", "_validate_shared_safety", "_wait_for_live_dd_observer"):
                fixtures.enter_context(patch.object(gate, name))
            fixtures.enter_context(patch.object(guard, "read_known_file", side_effect=lambda *_: state_bytes()))
            fixtures.enter_context(patch.object(gate, "read_json", side_effect=lambda *_: (state, state_bytes()[1])))
            signed = fixtures.enter_context(patch.object(gate, "_safe_flat_get", return_value={"positions": 0, "orders": 0}))

            report = guard.immutable_stage_for_q102(plan, "0" * 64)
            self.assertEqual(report["fetSourceSha"], qaon7.FET_SHA)
            self.assertEqual(report["fetPreviousQ102Pin"], qaon7.PREVIOUS)
            signed.assert_called_once()

            state["runtimeCommitSha"] = qaon7.PREVIOUS
            with self.assertRaisesRegex(ValueError, "FET_STATE_SOURCE_SHA_MISMATCH"):
                guard.immutable_stage_for_q102(plan, "0" * 64)
            state["runtimeCommitSha"] = qaon7.FET_SHA
            for key, reason in (("pending", "PENDING"), ("position", "POSITION"), ("manualReview", "MANUAL_REVIEW")):
                with self.subTest(key=key):
                    state[key] = {"symbol": "FETUSDT"}
                    with self.assertRaisesRegex(ValueError, f"FET_STATE_{reason}_PRESENT"):
                        guard.immutable_stage_for_q102(plan, "0" * 64)
                    state[key] = None
            signed.assert_called_once()

    def test_preserves_lifecycle_and_rejects_outstanding_issued_entry(self):
        persisted = b'{"version":1,"lifecycle":{"filledAt":1797000000000}}\n'
        metadata = {"uid": 1000, "gid": 1000, "mode": 0o600, "sha256": gate.sha256(persisted)}
        plan = {"qaon7LifecycleSha256": metadata["sha256"]}
        with patch.object(qaon7, "read_known_file", return_value=(metadata, persisted)), patch.object(qaon7, "ACTIVE_ISSUANCE") as active:
            active.exists.return_value = active.is_symlink.return_value = False
            qaon7.verify_preserved_entry_state(plan)
            active.exists.return_value = True
            with self.assertRaisesRegex(ValueError, "Q102_INDEPENDENT_ISSUANCE_ALREADY_OPEN"):
                qaon7.verify_preserved_entry_state(plan)
            active.exists.return_value = False
            with self.assertRaisesRegex(ValueError, "QAON7_LIFECYCLE_PREDECESSOR_CHANGED"):
                qaon7.verify_preserved_entry_state({"qaon7LifecycleSha256": "0" * 64})

    def test_exact_archive_overlap_and_current_closed_hours(self):
        anchor = 1740787200000
        size = 181
        clock = anchor + size * qaon7.HOUR_MS
        bars = [[anchor + i * qaon7.HOUR_MS, 100, 102, 98, 101, 12, 1_212] for i in range(size)]
        seed = {"schema": "disdex-q102-qaon7-anchored-h1/v1", "anchorTs": anchor,
                "candles": {"AVAXUSDT": bars, "BTCUSDT": bars}}
        fields = ("timestampMs", "open", "high", "low", "close", "baseVolume", "quoteVolume")
        cached = {"candlesBySymbol": {
            symbol: [dict(zip(fields, bar, strict=True)) for bar in bars]
            for symbol in ("AVAXUSDT", "BTCUSDT")
        }}
        self.assertEqual(qaon7.verify_seed_overlap(seed, cached, clock), {"AVAXUSDT": size, "BTCUSDT": size})
        stale = copy.deepcopy(cached)
        stale["candlesBySymbol"]["BTCUSDT"].pop(90)
        with self.assertRaisesRegex(Exception, "QAON7_LIVE_H1_NOT_CURRENT"):
            qaon7.verify_seed_overlap(seed, stale, clock)
        cached["candlesBySymbol"]["AVAXUSDT"][0]["baseVolume"] += 1
        with self.assertRaisesRegex(Exception, "QAON7_SEED_LIVE_HISTORY_CONFLICT"):
            qaon7.verify_seed_overlap(seed, cached, clock)

    def test_q102_only_warmup_then_fet_resume_under_the_publish_lease(self):
        self.run_swap(False)

    def test_same_release_fet_rebind_failure_restores_both_predecessors(self):
        self.run_swap(True)

    def run_swap(self, fail_after_resume):
        def row(scope, source):
            unit = f"disdex-{scope.lower().replace('_', '-')}@{source}.service"
            return {"scope": scope, "sha": source, "pin": [source, unit], "unit": unit, "artifacts": []}

        before = {"runners": [row(scope, "a" * 40) for scope in boot.TAGS]}
        after = {"runners": [
            row(item["scope"], "b" * 40) if item["scope"] == qaon7.Q102 else item for item in before["runners"]
        ]}
        cohort = RunnerCohort(before, after, scopes=[qaon7.Q102, qaon7.FET], deferred_fet_owner_rebind=True)
        active = {item["unit"] for item in cohort.before.values()}
        before_units = active.copy()
        q102_new = cohort.after[qaon7.Q102]["unit"]
        fet = cohort.before[qaon7.FET]["unit"]
        sequence = []

        def unit_status(unit):
            running = unit in active
            source = unit.split("@")[1][:-len(".service")]
            return {"ActiveState": "active" if running else "inactive", "SubState": "running" if running else "dead",
                    "WorkingDirectory": str(boot.RELEASES / source), "NeedDaemonReload": "no",
                    "MainPID": "123" if running else "0"}

        def systemctl(action, rows):
            units = {item["unit"] for item in rows.values()}
            if action == "start":
                self.assertFalse(active & units)
                active.update(units)
            else:
                active.difference_update(units)
            sequence.append((action, units))

        class Lease:
            held = True

            def __enter__(self):
                return self

            def __exit__(self, *_):
                self.held = False

            def assert_held(self):
                assert self.held

            def release(self):
                self.held = False

        def verify_cycles():
            self.assertEqual(active, {q102_new}, "FET must wait while the new Q102 has no order authority")

        def publish(lease):
            lease.assert_held()
            cohort.resume_rebound_fet()
            self.assertEqual(active, {q102_new, fet})
            if fail_after_resume:
                raise RuntimeError("simulate failed final FET identity")
            return {"status": "CAPACITY_JOINT_AUTHORITY_COMMITTED"}

        def switch():
            return switch_runner_cohort(
                cohort, Lease, signed_flat=lambda: {}, capture=lambda: None, prepare=lambda: None,
                verify_cycles=verify_cycles, publish=publish, restore=lambda: sequence.append("restore"),
                rollback_allowed=lambda: True, rollback_flat=lambda: {},
            )

        with (patch.object(cohort, "_active", side_effect=lambda: active.copy()),
              patch.object(boot, "run_state", side_effect=unit_status),
              patch.object(cohort, "_systemctl", side_effect=systemctl)):
            if fail_after_resume:
                with self.assertRaisesRegex(RuntimeError, "failed final FET identity"):
                    switch()
                self.assertEqual(active, before_units)
                self.assertIn("restore", sequence)
            else:
                self.assertEqual(switch()["status"], "CAPACITY_JOINT_AUTHORITY_COMMITTED")
                self.assertEqual(active, {q102_new, fet})


if __name__ == "__main__":
    unittest.main()
