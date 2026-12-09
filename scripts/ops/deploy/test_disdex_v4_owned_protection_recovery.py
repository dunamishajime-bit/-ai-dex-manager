from pathlib import Path
import hashlib
import unittest
from unittest.mock import patch

import disdex_v4_owned_protection_recovery as recovery


class OwnedStopRecoveryTests(unittest.TestCase):
    def test_only_v4_engine_is_projected_and_old_daemon_mount_is_preserved(self):
        old = b"[Unit]\nDescription=V4\n[Service]\nBindReadOnlyPaths=/old/daemon.ts.src:/live/daemon.ts\n"
        new, artifacts = recovery.render(old, Path("/root/projection"), b"engine")
        self.assertTrue(new.startswith(old))
        self.assertIn((str(Path("/root/projection") / "v12-v4-runner-engine.ts.src") + ":").encode(), new)
        self.assertIn(b"ExecStartPre=/usr/bin/sha256sum", new)
        self.assertEqual(len(artifacts), 2)
        before = {"runners":[{"scope":recovery.SCOPE,"artifacts":[
            [str(recovery.V4_CONFIG),hashlib.sha256(old).hexdigest()]]},{"scope":"HYPE","artifacts":[]}]}
        after = recovery.new_boot(before,old,{recovery.V4_CONFIG:new,**artifacts})
        self.assertEqual(after["runners"][1],before["runners"][1])
        self.assertEqual(dict(after["runners"][0]["artifacts"])[str(recovery.V4_CONFIG)],
                         hashlib.sha256(new).hexdigest())

    def test_verifies_three_distinct_reads_over_the_same_ledger(self):
        witness = [{"observedAt":i} for i in (100,101,102)]
        raw = b'{"state":{}}'
        with (
            patch.object(recovery,"read_known_file",return_value=({},raw)),
            patch.object(recovery,"verify_inventory",return_value=1) as verify,
            patch.object(recovery.gate,"_signed_account_get",side_effect=witness),
            patch.object(recovery.gate,"_now_ms",return_value=110),
        ):
            self.assertEqual(recovery.verify_inventory_read(3),1)
            self.assertEqual(verify.call_count,3)

    def test_ownership_change_aborts_before_restart(self):
        raw = b'{"state":{}}'
        with (
            patch.object(recovery,"read_known_file",return_value=({},raw)),
            patch.object(recovery,"verify_inventory",side_effect=[1,0,1]),
            patch.object(recovery.gate,"_signed_account_get",side_effect=[{"observedAt":i} for i in (100,101,102)]),
            patch.object(recovery.gate,"_now_ms",return_value=110),
            self.assertRaisesRegex(ValueError,"V4_OWNED_PROTECTION_OWNERSHIP_CHANGED"),
        ):
            recovery.verify_inventory_read(3)


if __name__ == "__main__":
    unittest.main()
