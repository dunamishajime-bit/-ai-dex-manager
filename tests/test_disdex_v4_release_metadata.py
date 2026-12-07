import json
from pathlib import Path
import sys
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts/ops/deploy"))
import disdex_v4_release_metadata as metadata


class V4ReleaseMetadataTest(unittest.TestCase):
    def test_plan_cannot_expand_the_files_runtime_or_order_authority(self):
        plan = {"schema": metadata.SCHEMA, "sourceSha": metadata.RUNTIME, "ordersEnabled": False,
                "killSwitchSha256": "a" * 64, "fileSha256": dict.fromkeys(metadata.FILES, "b" * 64)}
        self.assertEqual(metadata.load_plan(json.dumps(plan)), plan)
        changes = ({"ordersEnabled": True}, {"sourceSha": "c" * 40},
                   {"fileSha256": {**plan["fileSha256"], "../../etc/passwd": "b" * 64}},
                   {"fileSha256": {**plan["fileSha256"], metadata.FILES[0]: "not-a-sha"}})
        for change in changes:
            with self.assertRaisesRegex(ValueError, "V4_METADATA_PLAN_INVALID"):
                metadata.load_plan(json.dumps({**plan, **change}))
        directory = {**plan, "schema": metadata.DIRECTORY_SCHEMA, "releaseDirectoryMode": "02555"}
        self.assertEqual(metadata.load_plan(json.dumps(directory)), directory)
        with self.assertRaisesRegex(ValueError, "V4_METADATA_DIRECTORY_MODE_INVALID"):
            metadata.load_plan(json.dumps({**directory, "releaseDirectoryMode": "02775"}))
