import importlib.util
import sys
import types
import unittest
from unittest.mock import Mock, patch

if importlib.util.find_spec("fcntl") is None:
    sys.modules.setdefault("fcntl", types.ModuleType("fcntl"))

import disdex_aster_capacity_root as root


class RootTransitionTests(unittest.TestCase):
    def test_initial_signed_refresh_retries_after_budget_contention_and_checks_new_bytes(self):
        unit = "disdex-v4-dynamic-evidence-refresh@" + root.V4 + ".service"
        error = ValueError("SYSTEMD_FAILED:start:" + unit + ":")
        record = root.gate.canonical({"sha": root.V4, "planSha256": root.admission.V4_PLAN,
                                      "ordersEnabled": False, "authorizesTrading": False})
        with (patch.object(root.refresh, "root_file", side_effect=[b"old", record]),
              patch.object(root.gate, "wait_for_aster_rate_budget_quiet") as quiet,
              patch.object(root.gate, "systemctl", side_effect=[error, ""]) as ctl,
              patch.object(root.time, "sleep") as sleep, patch.object(root, "emit")):
            root.start_signed_refresh(unit)
        self.assertEqual(quiet.call_count, 2)
        self.assertEqual([call.args for call in ctl.call_args_list], [("start", unit), ("start", unit)])
        sleep.assert_called_once_with(4)
        with (patch.object(root.refresh, "root_file", return_value=record),
              patch.object(root.gate, "wait_for_aster_rate_budget_quiet"),
              patch.object(root.gate, "systemctl"),
              self.assertRaisesRegex(ValueError, "CAPACITY_V4_REFRESH_NOT_CURRENT")):
            root.start_signed_refresh(unit)
    def test_commit_revalidates_prior_completed_tick_only_for_this_lease_wait(self):
        scope = "PENGU_V8"
        row = {"scope": scope, "unit": "example.service", "sha": "a" * 40}
        runtime = {"MainPID": "17", "NRestarts": "0"}
        completed = {"schema": "disdex-runner-tick/v1", "runnerId": scope, "runtimeSha": row["sha"],
                     "expectedSha": row["sha"], "serviceUnit": row["unit"], "mode": "LIVE",
                     "workingDirectory": str(root.boot.RELEASES / row["sha"]),
                     "mainPid": 17, "tickStartedAt": 10, "tickCompletedAt": 20, "status": "held"}
        waiting = {**completed, "tickStartedAt": 31, "tickCompletedAt": 32, "status": "locked",
                   "reason": root.COMMIT_LOCK_REASONS[scope], "newOrdersAllowed": False}
        t = root.Transition.__new__(root.Transition)
        t.initial = {scope: runtime}
        t.verified_ticks = {scope: completed}
        with (patch.object(root.boot, "read_obj", return_value=waiting) as read,
              patch.object(root.boot, "now", return_value=40) as clock,
              patch.object(root.boot.Path, "read_bytes", return_value=b"0::/system.slice/example.service")):
            self.assertEqual(t.confirm_commit_tick(row, runtime, 5, 30), 20)
            self.assertIsNone(t.confirm_commit_tick(row, runtime, 5, 33))
            for changes in ({"status": "error"}, {"reason": "unrecognized"}, {"newOrdersAllowed": True}):
                read.return_value = {**waiting, **changes}
                self.assertIsNone(t.confirm_commit_tick(row, runtime, 5, 30))
            read.return_value = {**waiting, "runtimeSha": "b" * 40}
            with self.assertRaisesRegex(RuntimeError, "NEW_TICK_SCOPE_MISMATCH"):
                t.confirm_commit_tick(row, runtime, 5, 30)
            with self.assertRaisesRegex(ValueError, "CAPACITY_SUCCESSOR_RESTARTED"):
                t.confirm_commit_tick(row, {**runtime, "NRestarts": "1"}, 5, 30)
            clock.return_value = root.boot.TICK_MAX_AGE_MS[scope] + 21
            read.return_value = waiting
            self.assertIsNone(t.confirm_commit_tick(row, runtime, 5, 30))
    def test_dependency_recovery_refuses_to_stop_broker_used_by_a_successor(self):
        with (patch.object(root.boot, 'run_state', return_value={'MainPID': '17', 'ActiveState': 'active'}),
              patch.object(root.gate, 'systemctl') as ctl):
            with self.assertRaisesRegex(ValueError, 'CAPACITY_BROKER_CONSUMER_STILL_ACTIVE'):
                root.stop_unused_successor_broker()
        ctl.assert_not_called()

    def test_dependency_recovery_stops_only_the_exact_unused_source_bound_broker(self):
        states = [dict(MainPID='0', ActiveState='failed'), dict(MainPID='0', ActiveState='inactive'),
                  dict(MainPID='17', ActiveState='active', WorkingDirectory=str(root.gate.RELEASE_ROOT / root.V4)),
                  dict(MainPID='0', ActiveState='inactive')]
        with (patch.object(root.boot, 'run_state', side_effect=states),
              patch.object(root.Path, 'resolve', return_value=root.gate.RELEASE_ROOT / root.V4),
              patch.object(root.Path, 'read_bytes', return_value=('/' + root.successor_broker()).encode()),
              patch.object(root.gate, 'systemctl') as ctl):
            root.stop_unused_successor_broker()
        ctl.assert_called_once_with('stop', root.successor_broker())

    def test_dependency_recovery_requires_authentication_flat_venue_and_no_published_authority(self):
        inputs = root.gate.canonical({'releases': {'v4': {'previous': 'a' * 40}}})
        trace = Mock()
        lease = Mock(spec=['assert_held', 'release'])
        context = Mock()
        context.__enter__ = Mock(return_value=lease)
        context.__exit__ = Mock(return_value=False)
        with (patch.object(root.capacity, 'read_current', return_value={}),
              patch.object(root.capacity, 'preflight'), patch.object(root.admission.six, 'check_plan'),
              patch.object(root.Path, 'exists', return_value=False),
              patch.object(root.Path, 'is_symlink', return_value=False),
              patch.object(root, 'authenticate') as auth,
              patch.object(root, 'account_lease', return_value=context),
              patch.object(root.gate, '_safe_flat_get') as flat,
              patch.object(root, 'stop_unused_successor_broker') as stop,
              patch.object(root.boot, 'verify_shared'), patch.object(root.boot, 'verify_units'),
              patch.object(root, 'emit') as emit):
            for name, mock in [('auth', auth), ('flat', flat), ('stop', stop)]:
                trace.attach_mock(mock, name)
            root.recover_dependency(types.SimpleNamespace(run='123'), inputs, b'bundle', b'plan', {})
            self.assertEqual([call[0] for call in trace.mock_calls], ['auth', 'flat', 'stop'])
            self.assertTrue(auth.call_args.kwargs['consume'])
            self.assertFalse(emit.call_args.kwargs['activationPerformed'])
            with patch.object(root.Path, 'exists', return_value=True):
                with self.assertRaisesRegex(ValueError, 'CAPACITY_RECOVERY_AUTHORITY_PRESENT'):
                    root.recover_dependency(types.SimpleNamespace(run='123'), inputs, b'bundle', b'plan', {})
            self.assertEqual(stop.call_count, 1)
        lease.release.assert_called_once()

    def test_error_reason_preserves_fixed_code_without_paths_or_body(self):
        self.assertEqual(root.safe_error_code(ValueError('ROOT_DIR_INVALID:/etc/private/path')), 'ROOT_DIR_INVALID')
        self.assertEqual(root.safe_error_code(ValueError('private body')), 'ValueError')

    def test_authentication_binds_every_executor_and_both_campaigns_before_mutation(self):
        args = types.SimpleNamespace(inputs="inputs.json", bundle="bundle.json", candidate="a"*40, ci="123", run="456")
        inputs, bundle, executor = b"inputs", b"bundle", b"root code"
        plan = root.gate.canonical({
            "schema": "disdex-aster-capacity-joint-cutover/v1",
            "inputsSha256": root.gate.sha256(inputs), "bundleSha256": root.gate.sha256(bundle),
            "globalHold": "PRESERVE_ACTIVE", "orders": "PRESERVE_EXACT_SCOPED_AUTHORITY",
            "reserveSafetyCapacity": False, "executorsSha256": {"root.py": root.gate.sha256(executor)},
        })
        data = {"inputs.json": inputs, "bundle.json": bundle, "root.py": executor}
        for goal, charter in root.CHARTERS.items():
            data[goal + ".json"] = root.gate.canonical({
                "goalFingerprint": charter["fingerprint"], "executionPlanSha256": root.gate.sha256(plan)})
        with (patch.object(root, "immutable_bytes", side_effect=lambda path, *_: data[path.name]),
              patch.object(root, "owner_rows", return_value=[]),
              patch.object(root, "authorize_joint_cutover", return_value={}) as authorize):
            root.authenticate(plan, args, {}, consume=True)
            self.assertTrue(authorize.call_args.kwargs["consume"])
            data["root.py"] = b"unreviewed code"
            with self.assertRaisesRegex(ValueError, "CAPACITY_ROOT_EXECUTOR_MISMATCH"):
                root.authenticate(plan, args, {}, consume=True)
            self.assertEqual(authorize.call_count, 1)

    def test_restore_verifies_authorities_before_any_file_or_service_mutation(self):
        transition = root.Transition.__new__(root.Transition)
        transition.no_authority = Mock(return_value=False)
        with patch.object(root.gate, "systemctl") as systemctl:
            with self.assertRaisesRegex(ValueError, "CAPACITY_ROLLBACK_ENTRY_AUTHORITY_PRESENT"):
                transition.restore()
        systemctl.assert_not_called()

    def test_idle_dd_readiness_checks_only_the_idle_scope_of_a_split_sha_release(self):
        with patch.object(root.gate, "_validate_live_dd_observer") as observer:
            root.gate._wait_for_live_dd_observer(root.gate.CAPACITY_V52_SOURCE_SHA, "IDLE")
        observer.assert_called_once_with(root.gate.CAPACITY_V52_SOURCE_SHA, "IDLE")

    def test_capture_disables_old_refresh_before_snapshot_so_reboot_cannot_reactivate_it(self):
        transition = root.Transition.__new__(root.Transition)
        transition.old_refresh = 'old-refresh'
        with (patch.object(root.gate, '_service_property', return_value='enabled'),
              patch.object(root.gate, 'systemctl', side_effect=[None, RuntimeError('stop-test')]) as ctl):
            with self.assertRaisesRegex(RuntimeError, 'stop-test'):
                transition.capture()
        self.assertTrue(transition.timer_enabled)
        self.assertEqual(ctl.call_args_list[0].args, ('disable', '--now', 'old-refresh.timer'))

    def test_failed_cutover_restores_previous_timer_enablement(self):
        for was_enabled in (True, False):
            transition = root.Transition.__new__(root.Transition)
            transition.no_authority = Mock(return_value=True)
            transition.old_refresh, transition.new_refresh = 'old-refresh', 'new-refresh'
            transition.installed, transition.masks, transition.snapshot_digest = [], {}, None
            transition.timer_enabled = was_enabled
            transition.deployment_exclusive = True
            with (patch.object(root.Path, 'exists', return_value=False),
                  patch.object(root, 'stop_unused_successor_broker'),
                  patch.object(root.gate, '_service_property', return_value='not-found'),
                  patch.object(root.gate, 'systemctl') as ctl, patch.object(root, 'emit')):
                transition.restore()
            enable_calls = [c.args for c in ctl.call_args_list if c.args[0] == 'enable']
            self.assertEqual(enable_calls, [('enable', '--now', 'old-refresh.timer')] if was_enabled else [])

    def test_warmup_allows_shared_maintenance_then_reacquires_exclusive_on_failure(self):
        for fail in (False, True):
            transition = root.Transition.__new__(root.Transition)
            transition.new_refresh, transition.documents = 'new-refresh', {}
            transition.install, transition.deployment_fd = Mock(), 17
            transition.deployment_exclusive = True
            transition.observe_cycles = Mock(side_effect=ValueError('warmup') if fail else None)
            transition.capture_started_units = Mock()
            with (patch.object(root.refresh, 'refresh_units_for_release', return_value=(b'service', b'timer')),
                  patch.object(root, 'start_signed_refresh'),
                  patch.object(root.gate, 'systemctl'), patch.object(root, 'acquire_deployment_lock') as lock):
                if fail:
                    with self.assertRaisesRegex(ValueError, 'warmup'):
                        transition.verify_cycles()
                else:
                    transition.verify_cycles()
            self.assertEqual([c.args for c in lock.call_args_list], [(17,), (17,)])
            self.assertEqual(lock.call_args_list[0].kwargs, {'shared': True})
            self.assertTrue(transition.deployment_exclusive)

    def test_rollback_cannot_mutate_without_the_exclusive_deployment_lock(self):
        transition = root.Transition.__new__(root.Transition)
        transition.no_authority, transition.deployment_exclusive = Mock(return_value=True), False
        with patch.object(root.gate, 'systemctl') as ctl:
            with self.assertRaisesRegex(ValueError, 'CAPACITY_ROLLBACK_DEPLOYMENT_LOCK_REQUIRED'):
                transition.restore()
        ctl.assert_not_called()

    def test_failed_lock_conversion_does_not_claim_exclusive_ownership(self):
        transition = root.Transition.__new__(root.Transition)
        transition.new_refresh, transition.documents = 'new-refresh', {}
        transition.install, transition.deployment_fd, transition.deployment_exclusive = Mock(), 17, True
        transition.capture_started_units = Mock()
        with (patch.object(root.refresh, 'refresh_units_for_release', return_value=(b'service', b'timer')),
              patch.object(root, 'start_signed_refresh'),
              patch.object(root.gate, 'systemctl'),
              patch.object(root, 'acquire_deployment_lock', side_effect=TimeoutError('busy'))):
            with self.assertRaisesRegex(TimeoutError, 'busy'):
                transition.verify_cycles()
        self.assertFalse(transition.deployment_exclusive)

    def test_warmup_counts_genuine_new_pid_ticks_before_the_refresh_observer_started(self):
        transition = root.Transition.__new__(root.Transition)
        rows = [{'scope': scope, 'unit': scope + '.service'} for scope in root.boot.TAGS]
        transition.successor, transition.previous = root.gate.canonical({'runners': rows}), {}
        transition.initial = {scope: {'MainPID': '17', 'NRestarts': '0'} for scope in root.boot.TAGS}
        transition.start_floors = dict.fromkeys(root.boot.TAGS, 1000)
        transition.units, transition.safe = Mock(), Mock()
        transition.no_authority = Mock(return_value=True)
        counts = dict.fromkeys(root.boot.TAGS, 0)
        def tick(row, pid, floor, *, capture):
            self.assertEqual(pid, 17)
            self.assertEqual(floor, 1000)
            counts[row['scope']] += 1
            return 1500 + counts[row['scope']]
        with (patch.object(root.gate, '_now_ms', return_value=2000),
              patch.object(root.boot, 'verify_shared'),
              patch.object(root.boot, 'run_state', return_value={'MainPID': '17', 'NRestarts': '0'}),
              patch.object(root.boot, 'tick_at', side_effect=tick),
              patch.object(root.time, 'sleep'), patch.object(root, 'emit')):
            transition.observe_cycles()
        self.assertTrue(all(len(transition.cycles[s]) >= n for s, n in root.boot.MINIMUM_TICKS.items()))


if __name__ == "__main__":
    unittest.main()
