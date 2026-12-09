import copy
from contextlib import nullcontext
from pathlib import Path
import sys
from types import SimpleNamespace
import unittest
from unittest.mock import Mock, patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts/ops/deploy"))
import disdex_v4_peer_observation_recovery as mod


class V4PeerRecoveryContract(unittest.TestCase):
    def setUp(self):
        self.config = b"[Unit]\nRequires=broker.service\n\n[Service]\nBindReadOnlyPaths=/projected:/broker\n"

    def exercise(self, fail=False):
        boot = {"holdSha256": mod.HOLD, "runners": [{"scope": mod.SCOPE, "artifacts": [
            [str(mod.V4_CONFIG), mod.gate.sha256(self.config)], ["/existing.order-enable.json", "unchanged"]]}]}
        old = {path: ({"mode": 292, "uid": 0, "gid": 0, "sha256": mod.gate.sha256(raw)}, raw)
               for path, raw in {mod.V4_CONFIG: self.config, mod.BOOT_PATH: mod.gate.canonical(boot)}.items()}
        readback = copy.deepcopy(old)
        events = []

        def write(path, raw, meta):
            self.assertIn("approved", events)
            readback[path] = ({**meta, "sha256": mod.gate.sha256(raw)}, raw)

        def restore(_, paths, digest, expected, uid):
            self.assertEqual(digest, "snapshot")
            self.assertEqual(paths, [mod.V4_CONFIG, mod.BOOT_PATH])
            self.assertEqual(expected.keys(), old.keys())
            self.assertEqual(uid, 0)
            readback.update(old)
            events.append("restored")

        def cycles(*args):
            if fail:
                raise RuntimeError("missing decisions")
            return [1, 2, 3], 1234

        b = SimpleNamespace(sysctl=lambda *args: events.append(args), now=lambda: 1,
                            run_state=lambda u: {"unit": u},
                            verify_units=lambda cfg: {mod.SCOPE: {"OrderPermitCurrent": True}})
        lease = Mock(assert_held=Mock())
        receipt = Mock()
        with patch.multiple(mod, boot=b, read_known_file=lambda path, _: readback[path],
                            renewal_lease=lambda _: nullcontext(lease), verify_baseline=lambda _: {},
                            restore_one=write, restore_known_files=restore, capture_known_files=Mock(return_value="snapshot"),
                            observe_cycles=cycles, verify_daemon=Mock(), prove_local_flat=Mock(),
                            verify_unchanged_peers=Mock(), verify_runtime_permit=Mock(), verify_shared_safety=Mock(),
                            quiescent=lambda _: True, emit=receipt), patch.object(Path, "mkdir"), \
             patch.object(Path, "exists", return_value=False), patch.object(mod.gate, "trusted_dir"), \
             patch.object(mod.gate, "install_exact"):
            if fail:
                with self.assertRaisesRegex(RuntimeError, "missing decisions"):
                    mod.install({"patchSourceSha": "f" * 40}, b"reviewed source", old, boot, {}, "42",
                                lambda: events.append("approved"))
            else:
                mod.install({"patchSourceSha": "f" * 40}, b"reviewed source", old, boot, {}, "42",
                            lambda: events.append("approved"))
                self.assertEqual(receipt.call_args.kwargs["cycles"], [1, 2, 3])
        return old, readback, events

    def test_only_daemon_projection_changes_at_start(self):
        _, updated, events = self.exercise()
        self.assertEqual(events, ["approved", ("daemon-reload",), ("start", mod.UNIT)])
        self.assertIn(self.config.rstrip(b"\n"), updated[mod.V4_CONFIG][1])
        self.assertIn(b"/existing.order-enable.json", updated[mod.BOOT_PATH][1])

    def test_rollback_preserves_broker_and_exact_previous_boot(self):
        old, updated, events = self.exercise(fail=True)
        self.assertEqual(old, updated)
        self.assertEqual(events, ["approved", ("daemon-reload",), ("start", mod.UNIT),
                                  ("stop", mod.UNIT), "restored", ("daemon-reload",)])
