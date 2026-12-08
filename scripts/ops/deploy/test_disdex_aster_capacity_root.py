import importlib.util
import sys
import types
import unittest
from unittest.mock import Mock, patch

if importlib.util.find_spec("fcntl") is None:
    sys.modules.setdefault("fcntl", types.ModuleType("fcntl"))

import disdex_aster_capacity_root as root


class RootTransitionTests(unittest.TestCase):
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
            with (patch.object(root.refresh, 'refresh_units_for_release', return_value=(b'service', b'timer')),
                  patch.object(root.refresh, 'root_file', return_value=root.gate.canonical({'sha': root.V4})),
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
        with (patch.object(root.refresh, 'refresh_units_for_release', return_value=(b'service', b'timer')),
              patch.object(root.refresh, 'root_file', return_value=root.gate.canonical({'sha': root.V4})),
              patch.object(root.gate, 'systemctl'),
              patch.object(root, 'acquire_deployment_lock', side_effect=TimeoutError('busy'))):
            with self.assertRaisesRegex(TimeoutError, 'busy'):
                transition.verify_cycles()
        self.assertFalse(transition.deployment_exclusive)


if __name__ == "__main__":
    unittest.main()
