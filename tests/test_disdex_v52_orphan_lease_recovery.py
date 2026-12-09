import json
from pathlib import Path
import sys
import unittest
from unittest.mock import Mock, patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts/ops/deploy"))
import disdex_v52_orphan_lease_recovery as mod


class OrphanedCoordinatorLeaseTest(unittest.TestCase):
    def setUp(self):
        self.lease = {"schema": "disdex-account-lock/v1", "accountScope": "ASTER_FUTURES",
                      "ownerId": mod.OWNER, "expiresAt": 250, "reservations": []}
        self.meta = {"uid": 1000, "gid": 1000, "mode": 0o600, "sha256": "f" * 64}
        self.plan = {"leaseSha256": "f" * 64, "expiresAt": 250}

    def test_requires_exact_expired_unreserved_coordinator(self):
        mod.validate_lease(self.meta, json.dumps(self.lease).encode(), self.plan, 300)
        for changes in ({"ownerId": "V12_V4_RUNNER"}, {"reservations": [1]}, {"accountScope": "SPOT"}):
            with self.assertRaisesRegex(ValueError, "V52_ORPHAN_LEASE_NOT_ELIGIBLE"):
                mod.validate_lease(self.meta, json.dumps({**self.lease, **changes}).encode(), self.plan, 300)
        with self.assertRaisesRegex(ValueError, "V52_ORPHAN_LEASE_NOT_ELIGIBLE"):
            mod.validate_lease(self.meta, json.dumps(self.lease).encode(), self.plan, 249)

    def test_signed_positions_prevent_signature_and_archive(self):
        witness = Mock(return_value={"positions": 1, "orders": 0, "observedAt": 1})
        sign = Mock()
        with patch.object(mod, "check_state", return_value=(self.meta, b"old")), \
             patch.object(mod.gate, "_safe_flat_get", witness), patch.object(mod.os, "rename") as rename:
            with self.assertRaisesRegex(ValueError, "V52_ORPHAN_LEASE_FLATNESS_NOT_PROVEN"):
                mod.archive_exact(self.plan, "42", sign)
        self.assertEqual(witness.call_count, 3)
        sign.assert_not_called()
        rename.assert_not_called()

    def test_changed_lease_after_signature_is_never_archived(self):
        before = (self.meta, b"original")
        after = ({**self.meta, "sha256": "d" * 64}, b"replaced")
        witnesses = [{"positions": 0, "orders": 0, "observedAt": t} for t in (1, 2, 3)]
        sign = Mock()
        with patch.object(mod, "check_state", side_effect=[before, before, after]), \
             patch.object(mod.gate, "_safe_flat_get", side_effect=witnesses), \
             patch.object(mod.gate, "_now_ms", return_value=300), patch.object(mod.os, "rename") as rename:
            with self.assertRaisesRegex(ValueError, "V52_ORPHAN_LEASE_BYTES_CHANGED"):
                mod.archive_exact(self.plan, "42", sign)
        sign.assert_called_once()
        rename.assert_not_called()

    def test_archives_the_verified_file_only_after_three_reads_and_signature(self):
        pair = (self.meta, b"original")
        witness = [{"positions": 0, "orders": 0, "observedAt": t} for t in (1, 2, 3)]
        order = []
        sign = lambda: order.append("signed")
        def rename(src, target):
            self.assertEqual(order, ["signed"])
            self.assertEqual(src, mod.SHARED_LOCK)
            self.assertEqual(target.parent, mod.ARCHIVE)
            order.append("archived")

        with patch.object(mod, "check_state", return_value=pair), \
             patch.object(mod.gate, "_safe_flat_get", side_effect=witness), \
             patch.object(mod.gate, "_now_ms", return_value=300), \
             patch.object(mod.gate, "trusted_dir"), patch.object(mod, "sync_directory"), \
             patch.object(Path, "mkdir"), patch.object(Path, "exists", return_value=False), \
             patch.object(Path, "is_symlink", return_value=False), \
             patch.object(mod.os, "rename", side_effect=rename), \
             patch.object(mod, "read_known_file", return_value=pair), patch.object(mod, "emit") as emit:
            mod.archive_exact(self.plan, "42", sign)
        self.assertEqual(order, ["signed", "archived"])
        self.assertEqual(emit.call_args.kwargs["signedReads"], 3)
        self.assertIs(emit.call_args.kwargs["ordersEnabled"], False)
