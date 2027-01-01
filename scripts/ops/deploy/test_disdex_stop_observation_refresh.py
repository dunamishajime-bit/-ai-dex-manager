import json
from pathlib import Path
import sys
import types
import unittest
from unittest.mock import patch, Mock

import disdex_stop_observation_refresh as task


ROOT = Path(__file__).resolve().parents[3]
RAW = (ROOT/'docs/implementation'/task.FILE).read_bytes()
MODULE = (ROOT/'lib/resident-stop-observation.ts').read_bytes()
HELPER = Path(task.__file__).with_name('disdex_maintenance_20270101.py').read_bytes()
PLAN = (ROOT/'docs/implementation/disdex-maintenance-20270101.json').read_bytes()
HEAD = '1'*40


class RefreshTests(unittest.TestCase):
    def test_plan_and_verified_policy(self):
        task.config(RAW, MODULE)
        _, cfg = task.policy(HELPER, PLAN)
        self.assertFalse(cfg['ordersEnabled'])
        self.assertEqual(task.digest(task.binding(task.PRIOR)), task.OLD_BIND)
        with self.assertRaises(ValueError):
            task.policy(HELPER+b' ', PLAN)
        with self.assertRaises(ValueError):
            task.config(RAW, MODULE+b' ')
        for key, value in [('scope', 'FULL_PROJECT'), ('ordersEnabled', 0), ('ordersEnabled', True),
                           ('restartRunners', True), ('maxLocalDeferralRetries', 2),
                           ('preserveStops', False), ('writerSha', HEAD), ('target', 'other')]:
            with self.subTest(key=key), self.assertRaises(ValueError):
                task.config(json.dumps({**json.loads(RAW), key:value}).encode(), MODULE)

    def test_only_the_bound_writer_can_restart(self):
        m = Mock()
        m.trusted.return_value = task.binding(task.PRIOR)
        with patch.object(task, 'durable') as save:
            target = task.STORE/('refresh-'+HEAD)
            task.transition(m, task.PRIOR, target)
            save.assert_called_once_with(task.BIND, task.binding(target), replace=True)
            calls = [c.args for c in m.system.call_args_list]
            self.assertEqual(calls, [('daemon-reload',), ('restart', task.WRITER)])
            with self.assertRaises(ValueError):
                task.transition(m, target, task.PRIOR)
            self.assertEqual(m.system.call_count, 2)

    def test_failed_staging_never_publishes_partial_release(self):
        target = task.STORE/'candidate'
        stage = task.STORE/'.staging-test'
        with patch.object(task.tempfile, 'TemporaryDirectory') as staging, \
                patch.object(task.os.path, 'lexists', return_value=False), \
                patch.object(task, 'directory'), patch.object(task.os, 'rename') as rename, \
                patch.object(task, 'durable', side_effect=[None, OSError('interrupted')]) as write:
            staging.return_value.__enter__.return_value = str(stage)
            with self.assertRaisesRegex(OSError, 'interrupted'):
                task.prepare(Mock(), target, MODULE)
            rename.assert_not_called()
            self.assertEqual([c.args[0].parent for c in write.call_args_list], [stage, stage])
            staging.return_value.__exit__.assert_called_once()

    def test_damaged_approval_context_cannot_replace_binding(self):
        with patch.object(task, 'durable') as save:
            writer = Mock()
            writer.trusted.return_value = b'unexpected'
            with self.assertRaisesRegex(ValueError, 'BINDING_DRIFT'):
                task.transition(writer, task.PRIOR, task.STORE/('refresh-'+HEAD))
            save.assert_not_called()
            writer.system.assert_not_called()

    def simulate(self, mode, *, reject=False, fail_post=False):
        target = task.STORE/('refresh-'+HEAD)
        approval = Mock()
        if reject:
            approval.verify.side_effect = ValueError('INVALID_SIGNATURE')
        m = Mock()
        m.OPS = Mock()
        m.OPS.__truediv__ = Mock(return_value=Path(__file__))
        m.trusted.return_value = task.binding(target)
        m.props.return_value = {'MainPID':'42'}
        lock = types.SimpleNamespace(flock=Mock(), LOCK_EX=2, LOCK_SH=1, LOCK_NB=4)
        hooks = {'disdex_owner_approval': approval, 'fcntl': lock}
        with patch.dict(sys.modules, hooks), patch.object(task.os, 'geteuid', return_value=0, create=True), \
                patch.object(task, 'policy', return_value=(m, {})), \
                patch.object(task, 'snapshot', return_value=(False,'123')), \
                patch.object(task, 'check_live', return_value=({},100)), \
                patch.object(task, 'prepare') as stage, patch.object(task, 'transition') as change, \
                patch.object(task, 'confirm') as confirm:
            if fail_post:
                confirm.side_effect = [ValueError('NEW_PROOF_MISSING'), None]
            invoke = lambda: task.root(mode, RAW, HEAD, 'fixture', MODULE, HELPER, PLAN)
            if mode == 'check':
                self.assertEqual(invoke(), 'CHECK_READY')
                approval.verify.assert_not_called()
                stage.assert_not_called()
                change.assert_not_called()
            elif reject:
                with self.assertRaisesRegex(ValueError, 'INVALID_SIGNATURE'):
                    invoke()
                stage.assert_not_called()
                change.assert_not_called()
            else:
                if fail_post:
                    with self.assertRaisesRegex(ValueError, 'NEW_PROOF_MISSING'):
                        invoke()
                    self.assertEqual(change.call_count, 2)
                    change.assert_called_with(m, target, task.PRIOR)
                    self.assertEqual(confirm.call_count, 2)
                else:
                    self.assertEqual(invoke(), 'APPLIED_VERIFIED')
                    change.assert_called_once_with(m, task.PRIOR, target)
                grant = approval.verify.call_args
                self.assertEqual(grant.args[2:7], (task.REPO,HEAD,task.SCOPE,'dunamishajime-bit',task.digest(RAW)))
                self.assertFalse(grant.kwargs['orders_enabled'])
                self.assertEqual(grant.kwargs['route'], 'GITHUB_ACTIONS')

    def test_read_only(self):
        self.simulate('check')

    def test_rejected_approval(self):
        self.simulate('apply', reject=True)

    def test_failed_verification_restores_known_binding(self):
        self.simulate('apply', fail_post=True)

    def test_exact_approval(self):
        self.simulate('apply')


if __name__ == '__main__':
    unittest.main()
