import importlib.util
import unittest
from pathlib import Path


MODULE_PATH = Path(__file__).with_name("deploy") / "disdex_stable4_dd30_monitor_cutover.py"


def load_module():
    spec = importlib.util.spec_from_file_location("stable4_dd30_monitor_cutover", MODULE_PATH)
    if spec is None or spec.loader is None:
        raise RuntimeError("unable to load monitor cutover module")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


class Stable4Dd30MonitorCutoverTests(unittest.TestCase):
    def test_fet_monitor_exec_pins_runtime_sha_after_environment_files(self):
        module = load_module()
        target = "a" * 40
        unit = f"disdex-fet-brk48@{target}.service"

        rendered = module.dropin_text("FET_BRK48_RESIDUAL", target, unit)

        self.assertIn(
            f"DISDEX_RELEASE_SHA={target} DISDEX_RUNTIME_COMMIT_SHA={target} "
            f"DISDEX_RUNTIME_SHA={target} DISDEX_RELEASE_ROOT=/home/deploy/disdex-trading/releases/{target}",
            rendered,
        )
        self.assertIn("scripts/disdex-fet-brk48-shadow-runner.ts --daemon", rendered)


if __name__ == "__main__":
    unittest.main()
