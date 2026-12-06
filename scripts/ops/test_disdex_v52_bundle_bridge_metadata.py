from pathlib import Path
import hashlib
import json
import stat
from types import SimpleNamespace
import unittest
from unittest import mock

from scripts.ops.deploy import disdex_runner_scoped_order_enable as gate


class V52BridgeMetadataTests(unittest.TestCase):
    def test_bundle_readiness_accepts_only_digest_verified_read_only_group_migration(self):
        release = Path("/release")/gate.BUNDLE_SOURCE_SHA
        manifest = release/gate.V52_INTEGRATED_MANIFEST
        bridge = release/gate.V52_PREORDER_BRIDGE
        digest = hashlib.sha256(b"bridge").hexdigest()
        manifest_body = {"sourceSha256":{gate.V52_PREORDER_BRIDGE:digest}}
        files = {bridge:b"bridge", manifest:json.dumps(manifest_body).encode()}
        groups = dict.fromkeys(files,1000)
        manifest_digest = hashlib.sha256(files[manifest]).hexdigest()
        def lstat(path):
            return SimpleNamespace(st_mode=stat.S_IFREG|0o444,st_uid=0,st_gid=groups[path],st_size=len(files[path]))
        def chown(path, uid, gid, *, follow_symlinks):
            self.assertEqual((uid,gid,follow_symlinks),(0,0,False))
            groups[path] = gid
        with mock.patch("pathlib.Path.lstat",lstat), mock.patch("pathlib.Path.read_bytes",lambda p:files[p]), \
             mock.patch.object(gate,"read_json",side_effect=lambda p:(json.loads(files[p]),files[p])), \
             mock.patch.object(gate,"BUNDLE_V52_MANIFEST_SHA256",manifest_digest), mock.patch.object(gate.os,"chown",side_effect=chown,create=True):
            self.assertEqual(gate._verified_v52_bridge_sha256(release, allow_bundle_gid_normalization=True),digest)
            with self.assertRaisesRegex(ValueError,"ROOT_FILE_NOT_IMMUTABLE"):
                gate._verified_v52_bridge_sha256(release)
            gate._normalize_bundle_v52_bridge_metadata(release)
            self.assertEqual(groups,{bridge:0,manifest:0})
            self.assertEqual(gate._verified_v52_bridge_sha256(release),digest)
            files[manifest] += b" "
            with self.assertRaisesRegex(ValueError,"V52_BUNDLE_MANIFEST_DIGEST_MISMATCH"):
                gate._verified_v52_bridge_sha256(release, allow_bundle_gid_normalization=True)

    def test_group_migration_never_accepts_writable_or_nonroot_files(self):
        for mode, uid, gid in [(0o644,0,1000),(0o444,1000,1000),(0o444,0,1002)]:
            with self.subTest(mode=mode,uid=uid,gid=gid):
                path = mock.Mock()
                path.lstat.return_value = SimpleNamespace(st_mode=stat.S_IFREG|mode,st_uid=uid,st_gid=gid)
                with self.assertRaisesRegex(ValueError,"ROOT_FILE_NOT_IMMUTABLE"):
                    gate._v52_bridge_file_metadata(path, allow_bundle_gid_normalization=True)

if __name__ == "__main__":
    unittest.main()
