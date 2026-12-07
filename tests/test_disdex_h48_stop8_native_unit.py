import unittest

from scripts.ops.deploy.disdex_h48_stop8_native_unit import h48_native_dropin


class H48NativeUnitTest(unittest.TestCase):
    def test_native_boot_binds_exact_certificate_and_uses_its_own_writable_state(self):
        sha, plan = "a" * 40, "b" * 64
        text = h48_native_dropin(sha, plan).decode()
        for exact in (
            f"WorkingDirectory=/home/deploy/disdex-trading/releases/{sha}",
            f"DISDEX_H48_PLAN_SHA256={plan}",
            f"DISDEX_H48_RUNTIME_SHA={sha}",
            f"DISDEX_H48_SERVICE_UNIT=disdex-hype-long@{sha}.service",
            "DISDEX_H48_SCOPED_PREACTIVATION=true",
            "DISDEX_STABLE4_DD_RUNNER=HYPE",
            "DISDEX_STABLE4_DD_PREORDER_REQUIRED=true",
            "scripts/disdex-hype-h48-native-live.ts",
            f"/var/lib/disdex/hype-h48/live/{sha}",
            f"/var/lib/disdex/hype-h48/stop8/{sha}",
            f"/var/lib/disdex/hype-h48/stop8-retirement/{sha}",
            "/var/lib/disdex/runner-health/ticks",
        ):
            self.assertIn(exact, text)
        self.assertIn("ExecStart=\n", text)
        self.assertIn("ExecStartPre=\n", text)
        self.assertNotIn("hype-zec-long/runner.json", text)
        self.assertNotIn("disdex-hype-trend-live-runner.ts", text)
        self.assertNotIn("GLOBAL_CLEAR", text)

    def test_untrusted_sha_cannot_change_a_systemd_directive(self):
        with self.assertRaises(ValueError):
            h48_native_dropin("a" * 39 + "\n", "b" * 64)
        with self.assertRaises(ValueError):
            h48_native_dropin("a" * 40, "../order-enable")


if __name__ == "__main__":
    unittest.main()
