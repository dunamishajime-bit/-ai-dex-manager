import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from disdex_v4_isolated_certification_session import monitor_dropin


class IsolatedCertificationSessionTests(unittest.TestCase):
    def test_the_dropin_disables_trading_and_bounds_the_proof_session(self):
        sha = "a" * 40
        unit, root, raw = monitor_dropin(sha)
        text = raw.decode("ascii")
        self.assertEqual(unit, "disdex-v12-v4-monitor@" + sha + ".service")
        self.assertIn("V12_V4_ORDERS_ENABLED=false", text)
        self.assertIn("V12_V4_OPERATION_MODE=MONITOR_ONLY", text)
        self.assertIn("RuntimeMaxSec=6min", text)
        self.assertIn("Restart=no", text)
        self.assertIn(f"DISDEX_RUNNER_TICK_HEARTBEAT_ROOT={root.as_posix()}", text)
        self.assertIn("ReadWritePaths=/var/lib/disdex/shared/aster-signer-nonces", text)
        self.assertNotIn("/var/lib/disdex/runner-health/ticks", text)
        self.assertIn("scripts/v12-v4-monitor-only-runner.ts --daemon", text)

    def test_no_runtime_path_override_from_the_plan(self):
        for invalid in ["c"*39, "c"*40+"\n", "c"*39+"/", "C"*40]:
            with self.assertRaisesRegex(ValueError, "V4_ISOLATED_SHA_INVALID"):
                monitor_dropin(invalid)


if __name__ == "__main__":
    unittest.main()
