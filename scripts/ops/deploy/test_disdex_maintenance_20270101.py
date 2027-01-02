"""Offline contract tests for the no-order maintenance workflow."""
import hashlib
import json
import os
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import patch

sys.path.insert(0,str(Path(__file__).resolve().parent))
import disdex_maintenance_20270101 as c


class Contracts(unittest.TestCase):
    def setUp(self):
        self.raw = (Path('docs/implementation')/c.FILE).read_bytes()
        self.cfg = c.config(self.raw)
        if os.name == 'nt':
            for name in ('O_NOFOLLOW','O_NONBLOCK'):
                if not hasattr(os,name):
                    self.enterContext(patch.object(os,name,0,create=True))
            if not hasattr(os,'fchmod'):
                def test_mode(fd, mode):
                    self.assertEqual(mode,0o644)
                    self.assertTrue(os.fstat(fd).st_size>0)
                self.enterContext(patch.object(os,'fchmod',test_mode,create=True))
        self.pacer = {'__name__':'test'}
        exec(compile(c.PACER,'monitor-quiet.py','exec'), self.pacer)

    def test_manifest(self):
        self.assertEqual(c.digest(self.raw),hashlib.sha256(self.raw).hexdigest())
        for field in ('ordersEnabled','restartRunners'):
            with self.assertRaises(ValueError):
                c.config(json.dumps({**self.cfg,field:True}))
        with self.assertRaises(ValueError):
            c.config(json.dumps({**self.cfg,'changes':{'intervalSeconds':90}}))

    def test_admission(self):
        probe = self.pacer['available']
        with tempfile.TemporaryDirectory() as root:
            d=Path(root)
            p=d/'aster-rate-budget.json'
            for t,cd,ok in [(9,0,True),(10,0,True),(11,0,False),(8,12,False)]:
                p.write_text(json.dumps(dict(schema='disdex-aster-rate-budget/v1',nextAllowedAt=t,cooldownUntil=cd)))
                self.assertEqual(probe(d,10),ok)
            p.write_text(json.dumps(dict(schema='disdex-aster-rate-budget/v1',nextAllowedAt=5)))
            for name in ('account-order.lock','aster-rate-budget.json.lock'):
                (d/name).touch()
                self.assertFalse(probe(d,10))
                (d/name).unlink()
            p.write_text('{}')
            self.assertFalse(probe(d,10))
            if os.name=='posix':
                p.rename(d/'other')
                p.symlink_to(d/'other')
                with self.assertRaises(OSError):
                    probe(d,10)

    def test_sustained_quiet_and_upper_bound(self):
        clock=[]
        quiet=self.pacer['wait_quiet']
        for n in range(65):
            samples=iter([False]*n+[True]*65)
            clock.clear()
            self.assertEqual(quiet(lambda:next(samples),clock.append),n<=62)
            self.assertLessEqual(sum(clock),8)
        clock.clear()
        seq=iter([True,True,False]*22)
        self.assertFalse(quiet(lambda:next(seq),clock.append))
        self.assertEqual(sum(clock),8)
        self.assertIn('else 255',c.PACER)

    def test_bounded_window_only(self):
        self.assertEqual(c.PREVIOUS_PACER.replace('range(33)', 'range(65)').replace('i < 32:', 'i < 64:'), c.PACER)
        self.assertEqual(c.digest(c.PREVIOUS_PACER.encode()),self.cfg['priorQuietSha256'])
        self.assertEqual(c.digest(c.PACER.encode()),self.cfg['quietSha256'])
        for field in ('priorQuietSha256','quietSha256','rollback'):
            with self.assertRaises(ValueError):
                c.config(json.dumps({**self.cfg,field:"invalid"}).encode())

    def test_quiet_upgrade_only_and_rollback(self):
        with tempfile.TemporaryDirectory() as d, patch.object(c,'SYSTEM',Path(d)), \
             patch.object(c,'system') as commands,patch.object(c,'trusted',side_effect=lambda p:p.read_bytes()):
            path=c.quiet_path()
            path.parent.mkdir()
            path.write_bytes(c.PREVIOUS_PACER.encode())
            with self.assertRaisesRegex(ValueError,'QUIET_DRIFT'):
                c.replace_quiet(True,False)
            c.replace_quiet(False,True)
            self.assertTrue(c.quiet_version())
            c.replace_quiet(True,False)
            self.assertEqual(path.read_bytes(),c.PREVIOUS_PACER.encode())
            path.write_bytes(b'unknown')
            with self.assertRaisesRegex(ValueError,'QUIET_DRIFT'):
                c.replace_quiet(False,True)
            self.assertEqual(path.read_bytes(),b'unknown')
            self.assertEqual(list(path.parent.iterdir()),[path])
            commands.assert_not_called()

    def test_quiet_upgrade_rechecks_before_replace(self):
        with tempfile.TemporaryDirectory() as d, patch.object(c,'SYSTEM',Path(d)), \
             patch.object(c,'trusted',side_effect=[c.PREVIOUS_PACER.encode(),b'drift']):
            path=c.quiet_path()
            path.parent.mkdir()
            path.write_bytes(c.PREVIOUS_PACER.encode())
            with self.assertRaisesRegex(ValueError,'QUIET_DRIFT'):
                c.replace_quiet(False,True)
            self.assertEqual(path.read_bytes(),c.PREVIOUS_PACER.encode())
            self.assertEqual(list(path.parent.iterdir()),[path])

    def test_signed_upgrade_recovers_only_its_exact_helper(self):
        from unittest.mock import Mock
        with tempfile.TemporaryDirectory() as d:
            base=Path(d)
            for key in ('SYSTEM','OPS'):
                self.enterContext(patch.object(c,key,base))
            self.enterContext(patch.object(c.os,'geteuid',return_value=0,create=True))
            self.enterContext(patch.object(c,'trusted',side_effect=lambda p:p.read_bytes()))
            (base/'deployment-execution.lock').touch()
            path=c.quiet_path()
            path.parent.mkdir()
            path.write_bytes(c.PREVIOUS_PACER.encode())
            verifier=Mock()
            self.enterContext(patch.dict(sys.modules,{'fcntl':Mock(LOCK_EX=2,LOCK_NB=4,LOCK_SH=1),
                                                     'disdex_owner_approval':verifier}))
            for name, result in (('layout',True),('stable',({'a':1},12,0)),('check_runners',{'a':1}),
                                 ('guards',(12,0)),('verify_effective',None)):
                self.enterContext(patch.object(c,name,return_value=result))
            def run(mode):
                return c.root(mode,self.raw,'a'*40,'offline-placeholder')
            self.assertEqual(run('check'),'CHECK_READY')
            verifier.verify.assert_not_called()
            verifier.verify.side_effect=ValueError('REJECT')
            with self.assertRaisesRegex(ValueError,'REJECT'):
                run('apply')
            self.assertFalse(c.quiet_version())
            verifier.verify.side_effect=None
            with patch.object(c,'after_refresh',side_effect=ValueError('STALE')):
                with self.assertRaisesRegex(ValueError,'STALE'):
                    run('apply')
                self.assertFalse(c.quiet_version())
            with patch.object(c,'after_refresh'):
                self.assertEqual(run('apply'),'APPLIED_VERIFIED')
                self.assertTrue(c.quiet_version())
                self.assertFalse(verifier.verify.call_args.kwargs['orders_enabled'])
                with self.assertRaisesRegex(ValueError,'NO_CHANGE'):
                    run('apply')
                self.assertEqual(run('rollback'),'ROLLED_BACK')
                self.assertEqual(path.read_bytes(),c.PREVIOUS_PACER.encode())

    def test_timing_and_scope(self):
        changes=c.configs()
        self.assertEqual(len(changes),4)
        t,r=[b for p,b in changes.items() if p.name=='70-refresh.conf']
        self.assertIn(b'OnUnitActiveSec=60s',t)
        self.assertIn(b'RandomizedDelaySec=5s',t)
        self.assertIn(b'OnActiveSec=6s',r)
        self.assertIn(b'RandomizedDelaySec=2s',r)
        self.assertEqual(self.cfg['changes']['quietWaitLimitMs'],8000)
        self.assertLess(60+5+1+8+12,90)
        for p in changes:
            self.assertIn(p.parent.name,{c.SERVICE+'.d',c.TIMER+'.d',c.RETRY+'.d'})

    def test_install_and_rollback(self):
        with tempfile.TemporaryDirectory() as d, patch.object(c,'SYSTEM',Path(d)), \
             patch.object(c,'system') as system, patch.object(c,'verify_effective'), \
             patch.object(c,'layout',side_effect=[False,True,True,False]), \
             patch.object(c,'trusted',side_effect=lambda p:p.read_bytes()):
            c.switch(self.cfg,True)
            self.assertTrue(all(p.read_bytes()==b for p,b in c.configs().items()))
            c.switch(self.cfg,False)
            self.assertFalse(any(p.exists() for p in c.configs()))
            self.assertEqual([t.args for t in system.call_args_list],
                             [('daemon-reload',),('restart',c.TIMER)]*2)

    def test_rollback_on_failed_readback(self):
        with tempfile.TemporaryDirectory() as d, patch.object(c,'SYSTEM',Path(d)), \
             patch.object(c,'system'),patch.object(c,'verify_effective',side_effect=ValueError), \
             patch.object(c,'layout',side_effect=[False,True,False]), \
             patch.object(c,'trusted',side_effect=lambda p:p.read_bytes()):
            with self.assertRaises(ValueError):
                c.switch(self.cfg,True)
            self.assertFalse(any(p.exists() for p in c.configs()))

    def test_systemd_multiline(self):
        output='TimersMonotonic={ OnUnitActiveUSec=1min ; next_elapse=5min }\nTimersMonotonic={ OnBootUSec=30s ; next_elapse=30s }'
        with patch.object(c,'system',return_value=output):
            p=c.props(c.TIMER,'TimersMonotonic')
            self.assertIn('OnUnitActiveUSec=1min ',p['TimersMonotonic'])
            self.assertIn('OnBootUSec=30s',p['TimersMonotonic'])

    def test_refuse_identity_change(self):
        with patch.object(c,'stable',return_value=({'V4':20},1,3)):
            with self.assertRaisesRegex(ValueError,'IDENTITY_CHANGED'):
                with patch.object(c,'read',return_value={'updatedAt':3}):
                    c.after_refresh(self.cfg,({'V4':10},1,2),False,0)

    def test_checks_cannot_mutate(self):
        import inspect
        for fn in (c.stable,c.check_runners,c.boot_plan,c.guards,c.layout):
            for op in ('switch(', 'start(', 'write_', 'unlink(', 'os.replace('):
                self.assertNotIn(op,inspect.getsource(fn))

    def test_default_denies_activation(self):
        with patch.dict(os.environ,{},clear=True):
            with self.assertRaises(KeyError):
                c.dispatch()


if __name__=='__main__':
    unittest.main()
