"""Offline checks for a single service resource setting. Never start any unit."""
import hashlib
import json
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[1]
SERVICE = "disdex-vps-retention.service"
CONF = ROOT / "ops/systemd" / (SERVICE + ".d") / "80-read-budget.conf"
PLAN = ROOT / "docs/implementation/disdex-retention-io-plan.json"
EXPECTED = b"[Service]\nIOAccounting=yes\nIOReadBandwidthMax=/dev/vda 8M\n"


def validate(data, plan):
    if data != EXPECTED or hashlib.sha256(data).hexdigest() != plan["fileSha256"]:
        raise ValueError("unexpected resource directive")
    if (plan["schema"] != "disdex-retention-read-budget/v1" or plan["service"] != SERVICE
            or plan["file"] != CONF.name or plan["device"] != "/dev/vda"
            or type(plan["readBytesPerSecond"]) is not int or plan["readBytesPerSecond"] != 8 * 1024**2
            or plan["rollback"] != "remove-only-exact-added-drop-in"):
        raise ValueError("unexpected service or limit")
    if any(plan[key] is not False for key in ("ordersEnabled", "restartRunners", "startCleanup",
                                              "changeTimer", "changeDeletionPolicy")):
        raise ValueError("excess authority")
    if any(plan[key] is not True for key in ("requireInactive", "requireRootDeviceMatch", "verifyEffectiveReadLimit")):
        raise ValueError("missing verification")


class ReadBudget(unittest.TestCase):
    def setUp(self):
        self.data = CONF.read_bytes()
        self.plan = json.loads(PLAN.read_bytes())
        validate(self.data, self.plan)

    def test_rejects_commands_resets_and_different_devices(self):
        for change in (b"ExecStart=\n", b"IOReadBandwidthMax=\n", b"[Timer]\nOnActiveSec=1s\n",
                       b"ExecStartPost=/bin/true\n", b"IOWriteBandwidthMax=/dev/vda 8M\n"):
            data = self.data + change
            with self.assertRaises(ValueError):
                validate(data, dict(self.plan, fileSha256=hashlib.sha256(data).hexdigest()))
        for key, value in (("service","system.slice"), ("file","other.conf"), ("device","/dev/vdb"),
                           ("readBytesPerSecond",0), ("startCleanup",True), ("changeDeletionPolicy",True),
                           ("changeTimer",True), ("requireInactive",False), ("ordersEnabled",0),
                           ("restartRunners",True), ("requireRootDeviceMatch",False), ("verifyEffectiveReadLimit",False)):
            with self.assertRaises(ValueError):
                validate(self.data, {**self.plan, key:value})

    @unittest.skipUnless(sys.platform.startswith("linux"), "requires systemd parser on Linux")
    def test_systemd_parser_only(self):
        self.assertIsNotNone(shutil.which("systemd-analyze"))
        with tempfile.TemporaryDirectory() as work:
            task = Path(work) / "retention-read-limit-offline.service"
            task.write_bytes(b"[Unit]\nDefaultDependencies=no\n[Service]\nType=oneshot\nExecStart=/bin/true\n")
            folder = Path(str(task) + ".d")
            folder.mkdir()
            (folder / CONF.name).write_bytes(self.data)
            result = subprocess.run(["systemd-analyze","verify","--man=no","--generators=no",
                                     "--recursive-errors=no",str(task)], check=False, text=True,
                                    timeout=15, capture_output=True)
            self.assertEqual(result.returncode, 0, result.stderr)
            self.assertNotIn(CONF.name, result.stderr)


if __name__ == "__main__":
    unittest.main()
