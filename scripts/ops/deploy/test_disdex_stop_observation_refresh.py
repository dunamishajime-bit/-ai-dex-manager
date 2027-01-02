import json
import subprocess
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

    def test_no_partial_or_changed_aggregate_input(self):
        with self.assertRaisesRegex(ValueError, 'WRITER_INPUT'):
            task.phase_reads(b'wrong bytes')

    def test_phased_io_order_deadline_and_errors_without_network(self):
        # Synthetic source mirrors only the fixed layout, never private data.
        lines = [''] * 169
        lines[85:91] = ['    const [a, b, c, previous] = await Promise.all([',
                        '        read(0),', '        read(1),', '        read(2),',
                        '        read(3),', '    ]);']
        lines[148] = '    return [a, b, c, previous];'
        raw = ''.join(s+'\r\n' for s in lines).encode()
        with patch.object(task, 'INPUT_HASH', task.digest(raw)), \
                patch.object(task, 'OUTPUT_HASH', 'wrong'), \
                self.assertRaisesRegex(ValueError, 'WRITER_OUTPUT'):
            task.phase_reads(raw)
        with patch.object(task, 'digest', side_effect=[task.INPUT_HASH, task.OUTPUT_HASH]):
            fragment = task.phase_reads(raw).decode()
        test = r"""
const assert = require('node:assert/strict');
async function run(read, performance) {
""" + fragment + r"""
}
async function scenario(failed, slow) {
  const started = [], completed = [];
  let now = 0;
  const read = async n => {
    if (n === 2) assert.deepEqual([...completed].sort(), [0, 1, 3]);
    started.push(n);
    if (n === 1) await new Promise(resolve => setImmediate(resolve));
    if (n === slow) now = 20000;
    completed.push(n);
    if (n === failed) throw Error("mock failure");
    return n === 3 ? true : n;
  };
  const result = run(read, {now: () => now});
  if (failed >= 0 || slow >= 0) {
    await assert.rejects(result, failed >= 0 ? /mock failure/ : /RISK_READ_DEADLINE/);
  } else {
    assert.deepEqual(await result, [0, 1, 2, true]);
  }
  assert.deepEqual(started, failed === 2 || slow === 2 || (failed < 0 && slow < 0)
                            ? [0, 1, 3, 2] : [0, 1, 3]);
  assert.equal(completed.length, started.length);
}
(async () => {
  await scenario(-1, -1);
  for (const n of [0, 1, 2, 3]) await scenario(n, -1);
  for (const n of [1, 2]) await scenario(-1, n);
})().catch(error => { console.error(error); process.exitCode = 1; });
"""
        subprocess.run(['node', '-'], input=test, text=True, check=True, timeout=15)

    def test_second_binding_and_rollback(self):
        target = task.STORE/('refresh-'+HEAD)
        old, new = task.binding(task.PRIOR), task.binding(target)
        self.assertEqual(task.digest(old), task.OLD_BIND)
        self.assertEqual(old.count(b'BindReadOnlyPaths='), 1)
        self.assertEqual(new.count(b'BindReadOnlyPaths='), 2)
        self.assertIn(b'/aggregate.ts:'+task.AGGREGATE.as_posix().encode()+b'\n', new)
        self.assertEqual(task.sums(task.PRIOR, task.OLD_HASH).count(b'\n'), 1)
        self.assertIn(task.OUTPUT_HASH.encode(), task.sums(target, task.NEW_HASH))

    def test_changed_effective_file_rejected(self):
        with self.assertRaisesRegex(ValueError, 'EFFECTIVE_AGGREGATE'):
            task.check_effective_aggregate(Mock(trusted=Mock(return_value=b'wrong')), '42', True)

    def test_aggregate_digest_and_time_budget_are_bound(self):
        for field, val in [('aggregateInput', HEAD), ('aggregateOutput', HEAD),
                           ('publishDeadlineMs', 25000), ('readPhases', [3])]:
            with self.subTest(field=field), self.assertRaises(ValueError):
                task.config(json.dumps({**json.loads(RAW), field:val}).encode(), MODULE)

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
                patch.object(task, 'phase_reads', return_value=b'aggregate'), \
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
