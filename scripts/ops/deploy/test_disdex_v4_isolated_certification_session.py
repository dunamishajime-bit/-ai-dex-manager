import sys
import unittest
from pathlib import Path
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parent))
import disdex_v4_isolated_certification_session as session


class IsolatedCertificationSessionTests(unittest.TestCase):
    def test_the_dropin_disables_trading_and_bounds_the_proof_session(self):
        sha = "a" * 40
        unit, root, raw = session.monitor_dropin(sha)
        text = raw.decode("ascii")
        self.assertEqual(unit, "disdex-v12-v4-monitor@" + sha + ".service")
        self.assertIn("V12_V4_ORDERS_ENABLED=false", text)
        self.assertIn("V12_V4_OPERATION_MODE=MONITOR_ONLY", text)
        self.assertIn("RuntimeMaxSec=6min", text)
        self.assertIn("Restart=no", text)
        self.assertIn(f"DISDEX_RUNNER_TICK_HEARTBEAT_ROOT={root.as_posix()}", text)
        self.assertIn("DISDEX_ASTER_SHARED_CLOSED_BARS=true", text)
        self.assertIn(f"DISDEX_ASTER_SHARED_CLOSED_BARS_DIR={root.as_posix()}/aster-confirmed-klines-v1", text)
        self.assertNotIn("/var/lib/disdex/shared/aster-confirmed-klines-v1", text)
        self.assertIn("ReadWritePaths=/var/lib/disdex/shared/aster-signer-nonces", text)
        self.assertNotIn("/var/lib/disdex/runner-health/ticks", text)
        self.assertIn("scripts/v12-v4-monitor-only-runner.ts --daemon", text)
        self.assertIn(f"/usr/bin/node --import /home/deploy/disdex-trading/releases/{sha}/node_modules/tsx/dist/loader.mjs", text)
        for module, source in session.BUDGET_OVERLAY.items():
            release = f"/home/deploy/disdex-trading/releases/{sha}"
            self.assertIn(f"{release}/deploy/v4-staged-overlay/files/lib/{module}.src:{release}/lib/{module}", text)
        self.assertFalse(any("/var/lib/disdex/shared " in line for line in text.splitlines()
                             if line.startswith("ReadWritePaths=")))

    def test_sandbox_start_checks_match_the_private_writable_directory(self):
        _, root, raw = session.monitor_dropin("a" * 40)
        lines = raw.decode("ascii").splitlines()
        checks = [line for line in lines if line.startswith("ExecStartPre=")]
        self.assertEqual(checks, [
            "ExecStartPre=",
            "ExecStartPre=/usr/bin/test -f /home/deploy/disdex-trading/releases/%i/.disdex-release-sha",
            "ExecStartPre=/usr/bin/grep -Fxq %i /home/deploy/disdex-trading/releases/%i/.disdex-release-sha",
            "ExecStartPre=/usr/bin/test -f /home/deploy/disdex-trading/releases/%i/node_modules/tsx/dist/cli.mjs",
            "ExecStartPre=/usr/bin/test ! -L /home/deploy/disdex-trading/releases/%i/node_modules/tsx",
            f"ExecStartPre=/usr/bin/test -w {root.as_posix()}",
        ])
        self.assertIn("StateDirectory=", lines)

    def test_retry_accepts_failed_quiescent_unit_without_allowing_overlap(self):
        unit = "probe.service"
        for state, pid, dropins, expected in [
            ("inactive", "0", "", True),
            ("failed", "0", "", True),
            ("failed", "1", "", False),
            ("activating", "0", "", False),
            ("inactive", "0", "/other.conf", False),
        ]:
            with self.subTest(state=state, pid=pid, dropins=dropins):
                props = dict(ActiveState=state, MainPID=pid, DropInPaths=dropins)
                with patch.object(session, "prop", side_effect=lambda _unit, key: props[key]):
                    self.assertEqual(session.is_quiescent(unit), expected)

    def test_no_runtime_path_override_from_the_plan(self):
        for invalid in ["c"*39, "c"*40+"\n", "c"*39+"/", "C"*40]:
            with self.assertRaisesRegex(ValueError, "V4_ISOLATED_SHA_INVALID"):
                session.monitor_dropin(invalid)


if __name__ == "__main__":
    unittest.main()
