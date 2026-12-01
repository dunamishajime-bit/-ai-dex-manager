import importlib.util
import subprocess
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
MODULE = ROOT / "scripts/ops/deploy/disdex_runner_scoped_order_enable.py"


def load_module():
    spec = importlib.util.spec_from_file_location("runner_scoped_order_enable", MODULE)
    module = importlib.util.module_from_spec(spec)
    assert spec and spec.loader
    spec.loader.exec_module(module)
    return module


class RunnerRestartRecoveryTests(unittest.TestCase):
    def setUp(self):
        self.m = load_module()

    def test_transient_restart_failure_is_accepted_only_after_stable_new_pid(self):
        calls = []

        def fake_run(argv, **kwargs):
            calls.append(argv)
            self.assertEqual(argv[:2], ["systemctl", "restart"])
            return subprocess.CompletedProcess(argv, 2, "", "transient operator readiness")

        self.m.subprocess.run = fake_run
        self.m._wait_service_stable = lambda unit, previous_pid, timeout=90: 4321

        self.assertEqual(
            self.m._restart_service_and_wait(
                "disdex-fet-brk48@candidate.service", previous_pid=1234, timeout=30
            ),
            4321,
        )
        self.assertEqual(len(calls), 1)

    def test_restart_failure_still_fails_closed_when_service_never_stabilizes(self):
        def fake_run(argv, **kwargs):
            return subprocess.CompletedProcess(argv, 2, "", "persistent failure")

        self.m.subprocess.run = fake_run

        def never_stable(unit, previous_pid, timeout=90):
            raise RuntimeError("RUNNER_RESTART_NOT_STABLE")

        self.m._wait_service_stable = never_stable

        with self.assertRaisesRegex(RuntimeError, "SYSTEMD_FAILED:restart:disdex-fet-brk48@candidate.service"):
            self.m._restart_service_and_wait(
                "disdex-fet-brk48@candidate.service", previous_pid=1234, timeout=30
            )


if __name__ == "__main__":
    unittest.main()
