import json
import unittest
from unittest.mock import Mock, patch

import disdex_v4_owned_pending_refresh as recovery


class PendingRefreshTests(unittest.TestCase):
    def setUp(self):
        self.initial={"schema":"disdex-pending-exposure/v1","accountScope":"ASTER_FUTURES","updatedAt":100,
                      "entries":[{"status":"RELEASED","symbol":"AAVEUSDT","size":0.4}]}
        self.raw=json.dumps(self.initial).encode()

    def test_only_verified_timestamp_changes(self):
        self.assertEqual(json.loads(recovery.refresh_contents(self.raw,110)),{**self.initial,"updatedAt":110})

    def test_active_reservation_and_old_time_are_rejected(self):
        with self.assertRaises(ValueError):
            recovery.refresh_contents(json.dumps({**self.initial,"entries":[{"status":"RESERVED"}]}).encode(),110)
        with self.assertRaises(ValueError):
            recovery.refresh_contents(self.raw,100)

    def test_signature_failure_prevents_any_registry_write(self):
        from contextlib import nullcontext
        meta={"sha256":"a"*64,"uid":1000,"gid":1000,"mode":0o600}
        with (
            patch.object(recovery.gate,"trusted_dir") as directory,
            patch.object(recovery,"renewal_lease",return_value=nullcontext(Mock(spec=("assert_held",)))),
            patch.object(recovery,"verify_baseline",return_value=(meta,self.raw)),
            patch.object(recovery,"verify_inventory_read",return_value=1),
            patch.object(recovery.gate,"_now_ms",return_value=110),
            patch.object(recovery,"restore_one") as write,
            self.assertRaisesRegex(ValueError,"invalid signature"),
        ):
            recovery.apply_refresh({},{},"1",Mock(side_effect=ValueError("invalid signature")))
        write.assert_not_called()
        directory.assert_called_once_with(recovery.RESULTS,0o700)


if __name__ == "__main__":
    unittest.main()
