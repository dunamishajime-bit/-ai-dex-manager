import sys
import types
import unittest
from unittest.mock import patch, Mock
from pathlib import Path
from types import SimpleNamespace as NS
from contextlib import ExitStack

if sys.platform == "win32":
    sys.modules.setdefault("fcntl", types.ModuleType("fcntl"))

import disdex_v4_protected_q102_peer_recovery as v
import disdex_v4_protected_q102_peer_isolation as i


class ProtectedActivation(unittest.TestCase):
    def test_sequential_closed_set_and_renewals(self):
        plans = [v.expected_plan(x) for x in [i.V, i.Q, i.RV, i.RQ]]
        for doc in plans:
            path = Path(__file__).resolve().parents[3]/"docs/implementation/v4-protected-q102-peer"/(doc["phase"]+"-plan.json")
            self.assertEqual(path.read_bytes(), i.gate.canonical(doc))
        self.assertEqual([p["bootPlanSha256"] for p in plans], [v.RECHECK_BOOT, i.V_BOOT, i.V_BOOT, i.Q_BOOT])
        self.assertEqual([p["ordersEnabled"] for p in plans], [True, True, False, False])
        for a, b in zip(plans[:2], plans[2:]):
            self.assertEqual(a["successorBootSha256"], b["bootPlanSha256"])
            self.assertEqual(b["engineSha256"], i.V_SHA)
            self.assertFalse(b["allowRestart"])
            for plan in (a, b):
                self.assertTrue(plan["existingOrderAuthorityOnly"] and plan["requireV4Flat"] and plan["requireNoPending"])
                self.assertEqual(plan["holdSha256"], i.q.HOLD_SHA)
        self.assertEqual(plans[1]["scope"], i.q.Q102)
        self.assertEqual(plans[3]["q102PatchSha256"], i.Q_SHA)
        with self.assertRaises(Exception):
            v.expected_plan("skip")

    def test_no_stale_or_locked_tick_credit(self):
        for bad in ("locked", "error", "blocked", "failed"):
            self.assertFalse(i.accepted(v, i.q.Q102, dict(status=bad, reason="QUALITY102_CAUSAL_V1_POSITION_HELD")))
        self.assertFalse(i.accepted(v, v.SCOPE, dict(status="observing", reason="STALE")))
        self.assertTrue(i.accepted(v, i.q.Q102, dict(status="held", reason="QUALITY102_CAUSAL_V1_POSITION_HELD")))

    def test_partial_stop_fails_before_mutation(self):
        with patch.object(v, "pending_current"), patch.object(i.q, "account_proof", return_value=((1, "NEW"), "a")):
            with self.assertRaisesRegex(Exception, "STOP_IN_TRANSITION"):
                i.check_book(v, Mock(), {})

    def test_pid_change_blocks(self):
        with patch.object(i.q, "scope_identity", return_value=("active", "running", "3", "0", "/dir")):
            with self.assertRaisesRegex(Exception, "PEER_PROCESS_CHANGED"):
                i.unchanged_peers(v, {"test": {"ExecMainStartTimestampMonotonic":"2"}}, {"test": ("wrong",)}, "x")

    def test_failed_boot_digest_cannot_stop_runner(self):
        with patch.object(i.boot, "sysctl") as system:
            with self.assertRaisesRegex(Exception, "PEER_INPUT_CHANGED"):
                i.execute(v, NS(phase=i.Q), {}, b"wrong", b"patch", "no")
            system.assert_not_called()

    def simulate(self, fail_start=False, drift=False, q102=False):
        key = i.q.Q102 if q102 else v.SCOPE
        phase = i.Q if q102 else i.V
        unit = i.q.UNIT if q102 else v.UNIT
        files=(unit,Path("/target"),Path("/etc/test/patch/module"),b"checks",Path("/drop"),
               b"old",b"new",{},b"successor")
        contract = v.expected_plan(phase)
        mocked = {}
        with ExitStack() as stack:
            for owner, names in [(i,"ready capture_known_files restore_one restore_known_files read_known_file check_book unchanged_peers"),
                (i.q,"stopped bind_target scope_identity"), (i.gate,"trusted_dir install_exact"),
                (i.boot,"run_state inspect_units sysctl"), (v,"verify_units")]:
                for name in names.split():
                    mocked[name]=stack.enter_context(patch.object(owner,name))
            stack.enter_context(patch.object(Path,"mkdir"))
            stack.enter_context(patch.object(Path,"read_bytes", return_value=b"replacement"))
            stack.enter_context(patch.object(i,"plan",return_value={**contract,"patchSha256":i.gate.sha256(b"replacement")}))
            mocked["read_known_file"].side_effect=lambda p, uid: ("same" if p==v.LEASE else
                ({"sha256":"old"}, b"old" if p==files[4] else b"raw"))
            mocked["check_book"].side_effect=["proof","proof","drift" if drift else "proof","proof","proof"]
            mocked["bind_target"].return_value=files[2]
            mocked["scope_identity"].return_value=("active","running","1","0","/wd")
            mocked["verify_units"].return_value={key:dict(MainPID="2",ActiveState="active",SubState="running",NRestarts="0")}
            actions=[]
            def sysctl(*args):
                actions.append(args)
                if fail_start and args[0]=="start" and actions.count(args)==1:
                    raise RuntimeError("start failed")
            mocked["sysctl"].side_effect=sysctl
            def call():
                return i.switch(v,NS(phase=phase,run="123"),{},b"raw",b"replacement",Mock(spec=["assert_held"]),
                                {key:mocked["scope_identity"].return_value},"same","proof",files)
            if fail_start:
                with self.assertRaisesRegex(Exception,"ROLLBACK_ACCOUNT_CHANGED" if drift else "start failed"):
                    call()
                self.assertEqual(mocked["restore_known_files"].call_count,0 if drift else 1)
                self.assertEqual(actions.count(("start",unit)),1 if drift else 2)
            else:
                self.assertEqual(call()[0],2)
                self.assertEqual(actions,[("stop",unit),("daemon-reload",),("start",unit)])
            self.assertEqual([c.args[0] for c in mocked["restore_one"].call_args_list],[files[4],i.q.BOOT])

    def test_bounded_rollback(self):
        self.simulate(True)

    def test_no_restoration_over_account_change(self):
        self.simulate(True,True)

    def test_one_target_only(self):
        self.simulate()
        self.simulate(q102=True)
