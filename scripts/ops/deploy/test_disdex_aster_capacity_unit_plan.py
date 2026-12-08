from pathlib import Path, PurePosixPath
import sys
import unittest
from unittest.mock import patch

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
from disdex_aster_capacity_unit_plan import CACHE, render_hype_cache, render_v4_cache, rebase_unit_file
import disdex_runner_scoped_order_enable as gate


class UnitPlanTests(unittest.TestCase):
    def test_pinned_instance_paths_are_rebased_without_changing_shared_templates(self):
        old, new = "a" * 40, "b" * 40
        systemd = Path("/etc/systemd/system")
        origin = f"disdex-v12-v4@{old}.service"
        target = f"disdex-v12-v4@{new}.service"
        path = systemd / f"{origin}.d" / "zz-stable4-dd30-monitor-only.conf"
        raw = f"WorkingDirectory=/home/deploy/disdex-trading/releases/{old}\n".encode()
        mapped, content = rebase_unit_file(path, raw, origin, target)
        self.assertEqual(mapped, systemd / f"{target}.d" / path.name)
        self.assertEqual(content, raw.replace(old.encode(), new.encode()))
        shared = systemd / "disdex-v12-v4@.service"
        self.assertEqual(rebase_unit_file(shared, raw, origin, target), (shared, raw))
        with self.assertRaisesRegex(ValueError, "CAPACITY_UNIT_ARTIFACT_OUTSIDE_SYSTEMD"):
            rebase_unit_file(Path("/var/lib/disdex") / origin, raw, origin, target)

    def test_cache_switch_is_in_the_actual_sealed_launch_and_is_opt_in(self):
        sha = "a" * 40
        unit = f"disdex-v12-v4@{sha}.service"
        with patch.object(gate, "RELEASE_ROOT", PurePosixPath("/home/deploy/disdex-trading/releases")):
            _, old = gate._live_runtime_contract(runner="V12_V4", source_sha=sha, unit=unit)
            _, new = gate._live_runtime_contract(runner="V12_V4", source_sha=sha, unit=unit, confirmed_bars_cache=True)
        self.assertNotIn("DISDEX_ASTER_SHARED_CLOSED_BARS", old)
        self.assertIn("DISDEX_ASTER_SHARED_CLOSED_BARS=true", new)
        self.assertIn("DISDEX_ASTER_SHARED_CLOSED_BARS_DIR=" + CACHE, new)
        self.assertNotIn("RESERVE_SAFETY_CAPACITY", new)
        self.assertIn("V12_V4_ORDERS_ENABLED=true", new)

    def test_hype_and_v4_keep_dedicated_root_namespaces(self):
        sha = "a" * 40
        result = render_hype_cache(sha, "b" * 64).decode()
        self.assertIn("ExecStart=/usr/bin/env DISDEX_ASTER_SHARED_CLOSED_BARS=true", result)
        self.assertIn("DISDEX_H48_SCOPED_PREACTIVATION=true", result)
        self.assertIn("runtime-public-evidence:/var/lib/disdex/unified-deploy", result)
        v4 = render_v4_cache(sha).decode()
        self.assertIn(f"disdex-v4-rate-budget-broker@{sha}.service", v4)
        self.assertIn("disdex-aster-global-rate-budget.ts.src:", v4)
        self.assertIn("runtime-public-evidence:/var/lib/disdex/unified-deploy", v4)


if __name__ == "__main__":
    unittest.main()
