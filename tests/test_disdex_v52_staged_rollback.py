from contextlib import nullcontext
from pathlib import Path
import sys
from types import SimpleNamespace
import unittest
from unittest.mock import Mock, patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts/ops/deploy"))
import disdex_v52_staged_rollback as mod


class StagedV52RollbackTest(unittest.TestCase):
    def exercise(self, fail_protection=False):
        active = {mod.NEW_UNIT}
        events = []
        meta = {"sha256": "old-v52-state"}
        cfg = {"holdSha256": mod.HOLD}
        before = {mod.BOOT_PATH: {"sha256": "expected-boot"}}
        plan = {"snapshotSha256": "snapshot", "artifactsSha256": {str(k): mod.gate.sha256(b"archive") for k in mod.ARTIFACTS}}
        def command(op, unit=None):
            if op == "stop":
                self.assertIn("signed", events)
                active.remove(unit)
            if op == "start":
                self.assertEqual(active, set(), "never allow both V52 instances")
                self.assertIn("restore", events)
                active.add(unit)
            events.append((op, unit))

        def protection(_, *, staged):
            if fail_protection:
                raise ValueError("hold boundary changed")
            self.assertEqual(active, {mod.NEW_UNIT} if staged else set())
            return cfg

        def baseline(backup, paths, digest, expected, uid):
            self.assertEqual(backup, mod.SNAPSHOT)
            self.assertEqual(paths, mod.PATHS)
            self.assertEqual(digest, "snapshot")
            self.assertEqual(expected[mod.STATE], meta)
            self.assertEqual(expected[mod.BOOT_PATH], before[mod.BOOT_PATH])
            self.assertIsNone(expected[mod.MASK])
            self.assertEqual(uid, 1000)
            events.append("restore")

        lease = Mock(assert_held=Mock())
        fake_boot = SimpleNamespace(sysctl=command,
            verify_units=lambda _: {"V52": {"OrderPermitCurrent": True}},
            run_state=lambda u: {"ActiveState": "active", "SubState": "running", "MainPID": "123"} if u in active else {},
            verify_shared=Mock(),
        )
        grant = Mock(side_effect=lambda: events.append("signed"))
        with patch.multiple(mod, boot=fake_boot, account_lease=lambda *_: nullcontext(lease),
                            check_snapshot=lambda _: before, check_protection=protection,
                            staged_bytes=lambda _: {}, require_flat_state=lambda *_: (meta, b"state"),
                            capture_known_files=Mock(return_value="staged-snapshot"), restore_known_files=baseline,
                            immutable_bytes=lambda *_: b"archive", quiescent=lambda u: u not in active,
                            sync_directory=Mock(), emit=Mock()) as replacements, \
             patch.object(mod.gate, "_safe_flat_get", return_value={"orders": 0, "positions": 0}), \
             patch.object(mod.gate, "trusted_dir"), patch.object(Path, "mkdir"), patch.object(Path, "unlink"), \
             patch.object(Path, "is_symlink", return_value=True), patch.object(mod.os, "readlink", return_value="/dev/null"):
            if fail_protection:
                with self.assertRaisesRegex(ValueError, "hold boundary changed"):
                    mod.finish(plan, "42", grant)
            else:
                mod.finish(plan, "42", grant)
                mod.emit.assert_called_once()
                self.assertIs(mod.emit.call_args.kwargs["ordersEnabled"], False)
        lease.release.assert_called_once()
        return active, events, grant

    def test_rollback_stops_only_uncommitted_successor_then_restores_predecessor(self):
        active, events, grant = self.exercise()
        self.assertEqual(active, {mod.OLD_UNIT})
        self.assertEqual(events, ["signed", ("stop", mod.NEW_UNIT), "restore", ("daemon-reload", None), ("start", mod.OLD_UNIT)])
        grant.assert_called_once()

    def test_changed_hold_does_not_start_stop_or_request_signature(self):
        active, events, grant = self.exercise(fail_protection=True)
        self.assertEqual(active, {mod.NEW_UNIT})
        self.assertEqual(events, [])
        grant.assert_not_called()
