import hashlib
import json
import tempfile
import unittest
from pathlib import Path, PurePosixPath
from unittest.mock import patch
from types import SimpleNamespace

from scripts.ops.deploy import disdex_runner_scoped_order_enable as root

SHA = "a" * 40
BRIDGE = "scripts/disdex-stable4-python-order-preflight.ts"
MANIFEST = "docs/production/STABLE4_DD30_INTEGRATED_SOURCE_MANIFEST_20261123.json"


class V52PreorderLaunchTests(unittest.TestCase):
    def test_immutable_bridge_must_match_manifest_and_returns_the_actual_byte_digest(self):
        with tempfile.TemporaryDirectory() as tmp:
            release = Path(tmp)
            bridge = release / BRIDGE
            bridge.parent.mkdir()
            raw = b"// reviewed bridge\r\n"
            bridge.write_bytes(raw)
            manifest = release / MANIFEST
            manifest.parent.mkdir(parents=True)
            normalized = hashlib.sha256(raw.replace(b"\r\n", b"\n")).hexdigest()
            manifest.write_text(json.dumps({"sourceSha256": {BRIDGE: normalized}}))
            with patch.object(root, "root_immutable", return_value=SimpleNamespace(st_size=len(raw))) as immutable:
                self.assertEqual(root._verified_v52_bridge_sha256(release), hashlib.sha256(raw).hexdigest())
                self.assertEqual([call.args[0] for call in immutable.call_args_list], [manifest, bridge])
                bridge.write_bytes(b"// tampered\n")
                with self.assertRaisesRegex(ValueError, "V52_BRIDGE_SOURCE_MISMATCH"):
                    root._verified_v52_bridge_sha256(release)

    def test_dropin_exports_the_verified_pin_in_effective_launch(self):
        digest = "b" * 64
        with patch.object(root, "RELEASE_ROOT", PurePosixPath("/home/deploy/disdex-trading/releases")), \
             patch.object(root, "_verified_v52_bridge_sha256", return_value=digest) as verify:
            dropin = root.build_dropin(
                unit=f"disdex-v52-aster-only@{SHA}.service", runner="V52", source_sha=SHA,
                overlay_source=Path("/tmp/overlay"), base_target=Path("/tmp/common"), env_file=Path("/tmp/permit.env"),
            ).decode()
        verify.assert_called_once_with(PurePosixPath("/home/deploy/disdex-trading/releases") / SHA)
        command = next(line for line in dropin.splitlines() if line.startswith("ExecStart=/bin/sh"))
        self.assertIn(f"DISDEX_STABLE4_PY_BRIDGE_SOURCE_SHA={SHA}", command)
        self.assertIn(f"DISDEX_STABLE4_PY_BRIDGE_SHA256={digest}", command)
