from pathlib import Path
import json
import unittest
from unittest.mock import patch

import disdex_aster_capacity_boot_plan as successor
import disdex_aster_capacity_unit_plan as units
import disdex_runner_scoped_order_enable as gate


HERE = Path(__file__).resolve().parent
BUNDLE = json.loads((HERE.parents[2] / "docs/implementation/aster-capacity-permits-v1.json").read_bytes())
OLD = json.loads((HERE / "stable4-pinned-restart-20261208.json").read_bytes())
HYPE = "6d10d5f20fa0c0f1c018d2157cea6543be016506"
DIGEST = "b" * 64
HOLD = OLD["holdSha256"]


class BootPlanTests(unittest.TestCase):
    def setUp(self):
        self.bundle_hash = gate.sha256(gate.canonical(BUNDLE))
        sources = {row["runner"]: row["sourceSha"] for row in BUNDLE["runners"]}
        sources["HYPE_TREND_LONG"] = HYPE
        self.units = {}
        self.unit_files = {}
        self.artifacts = {}
        for row in OLD["runners"]:
            scope = row["scope"]
            source = sources[scope]
            unit = row["unit"].replace(row["sha"], source)
            self.units[scope] = source, unit
            for name, _ in row["artifacts"]:
                original = Path(name)
                if original.is_relative_to(successor.SYSTEMD):
                    path, _ = units.rebase_unit_file(original, b"", row["unit"], unit)
                    self.unit_files[path] = DIGEST
            self.unit_files[successor.SYSTEMD / (unit + ".d") / "verified.conf"] = DIGEST
            paths = successor.expected_authorities(scope, source, self.bundle_hash)
            self.artifacts[scope] = {path: DIGEST for path in paths}

    def build(self):
        return successor.build_successor_boot_plan(
            OLD, self.units, self.unit_files, self.artifacts, self.bundle_hash,
        )

    def test_successor_matches_seven_sources_and_keeps_shared_safety(self):
        next_plan = self.build()
        self.assertEqual(next_plan["holdSha256"], HOLD)
        self.assertEqual(next_plan["safety"], OLD["safety"])
        self.assertEqual(next_plan["tradingCurrent"], OLD["tradingCurrent"])
        self.assertEqual(next_plan["tradingPrevious"], OLD["tradingPrevious"])
        self.assertEqual(len(next_plan["runners"]), 7)
        for row in next_plan["runners"]:
            self.assertEqual(tuple(row["pin"]), self.units[row["scope"]])
            for path, digest in row["artifacts"]:
                self.assertNotIn("faa64802", path)
                self.assertEqual(digest, DIGEST)
            artifacts = dict(row["artifacts"])
            self.assertEqual({Path(path) for path in artifacts if not path.startswith("/etc/systemd/")},
                             self.artifacts[row["scope"]].keys())
        previous_hype = next(row for row in OLD["runners"] if row["scope"] == "HYPE_TREND_LONG")
        self.assertNotEqual(previous_hype["pin"][0], previous_hype["sha"])
        active_hype = next(row for row in next_plan["runners"] if row["scope"] == "HYPE_TREND_LONG")
        self.assertEqual(active_hype["pin"][0], active_hype["sha"])

    def test_scoped_successor_keeps_unselected_peer_rows_and_authority_unchanged(self):
        scope = "V52"
        _, name = self.units[scope]
        files = {path: checksum for path, checksum in self.unit_files.items()
                 if path.name == name or path.parent.name == name + ".d"}
        result = successor.build_successor_boot_plan(
            OLD, {scope: self.units[scope]}, files, {scope: self.artifacts[scope]},
            self.bundle_hash, scoped=True,
        )
        old = {row["scope"]: row for row in OLD["runners"]}
        current = {row["scope"]: row for row in result["runners"]}
        self.assertEqual(current[scope]["unit"], name)
        self.assertEqual({k: v for k, v in current.items() if k != scope},
                         {k: v for k, v in old.items() if k != scope})

    def test_scoped_marker_binds_only_the_changed_permit(self):
        prior_rows = [{"runner": row["runner"], "sourceSha": row["previousSourceSha"],
                       "planSha256": "a" * 64} for row in BUNDLE["runners"]]
        old = {"schema": "disdex-runner-bundle-activation/v1", "operator": "disdex-runner-bundle-order-enable",
               "scope": gate.BUNDLE_SCOPE, "active": True, "executionPlanSha256": "a" * 64,
               "approvalId": "5b5c4f17-c6ea-4d3d-9c66-69c4986b6a89", "killSwitchSha256": HOLD,
               "issuedAt": 1, "expiresAt": 1000, "runners": prior_rows}
        row = next(row for row in BUNDLE["runners"] if row["runner"] == "V52")
        p = {"schema": gate.BUNDLE_PERMIT_SCHEMA, "approvedSha": row["sourceSha"], "planSha256": row["planSha256"],
             "runner": "V52", "scope": "V52", "ordersEnabled": True, "bundleActivationPlanSha256": DIGEST,
             "approvalId": old["approvalId"], "killSwitchSha256": HOLD, "issuedAt": 10, "expiresAt": 900}
        value = json.loads(successor.render_scoped_activation(old, [row], {"V52": p}, DIGEST, 10))
        self.assertEqual(value["expiresAt"], 900)
        self.assertEqual(value["executionPlanSha256"], DIGEST)
        self.assertEqual([r for r in value["runners"] if r["runner"] != "V52"],
                         [r for r in old["runners"] if r["runner"] != "V52"])
        self.assertEqual(next(r for r in value["runners"] if r["runner"] == "V52")["sourceSha"],
                         row["sourceSha"])
        with self.assertRaisesRegex(ValueError, "SCOPED_REPLACEMENT_PERMIT_MISMATCH"):
            successor.render_scoped_activation(old, [row], {"V52": {**p, "scope": "PENGU_V8"}}, DIGEST, 10)

    def test_hype_requires_its_own_stop8_authority(self):
        self.artifacts["HYPE_TREND_LONG"] = self.artifacts["V12_V4"]
        with self.assertRaisesRegex(ValueError, "CAPACITY_BOOT_AUTHORITY_SCOPE_MISMATCH:HYPE_TREND_LONG"):
            self.build()

    def test_rejects_mixed_source_and_missing_fragments(self):
        _, unit = self.units["V52"]
        self.units["V52"] = ("f" * 40, unit)
        with self.assertRaisesRegex(ValueError, "CAPACITY_BOOT_PIN_INVALID:V52"):
            self.build()
        self.units["V52"] = (next(row["sourceSha"] for row in BUNDLE["runners"] if row["runner"] == "V52"), unit)
        del self.unit_files[successor.SYSTEMD / unit]
        with self.assertRaisesRegex(ValueError, "CAPACITY_BOOT_FRAGMENT_MISMATCH:V52"):
            self.build()

    def test_rejects_stale_runner_dropin(self):
        old = next(row["unit"] for row in OLD["runners"] if row["scope"] == "V52")
        self.unit_files[successor.SYSTEMD / (old + ".d") / "stale.conf"] = DIGEST
        with self.assertRaisesRegex(ValueError, "CAPACITY_BOOT_UNIT_FILE_UNBOUND"):
            self.build()

    def test_idle_capacity_rebind_requires_the_approved_predecessor(self):
        target = gate.CAPACITY_V52_SOURCE_SHA
        good = {"schema": "disdex-idle-priority-state/v2", "runtimeSha": gate.BUNDLE_SOURCE_SHA,
                "positions": [], "pending": None, "manualReview": None,
                "lastAcceptedBySymbol": {}, "failures": [], "updatedAt": 123_000}
        with (patch.object(gate, "IDLE_LIVE_STATE_PATH") as path,
              patch.object(gate, "read_json", return_value=(good, gate.canonical(good)))):
            path.exists.return_value = True
            path.lstat.return_value.st_mode = 0o100644
            path.lstat.return_value.st_uid = 1000
            path.lstat.return_value.st_size = 512
            self.assertEqual(gate._read_idle_flat_lineage(target)[0], good)
            good["runtimeSha"] = "9" * 40
            with self.assertRaisesRegex(ValueError, "IDLE_STATE_LINEAGE_IDENTITY_INVALID"):
                gate._read_idle_flat_lineage(target)

    def test_prepared_six_marker_and_environments_match_the_new_plan(self):
        permits = {}
        for row in BUNDLE["runners"]:
            permits[row["runner"]] = gate.canonical({
                "schema": gate.BUNDLE_PERMIT_SCHEMA, "runner": row["runner"],
                "approvalId": "5b5c4f17-c6ea-4d3d-9c66-69c4986b6a89", "approvedSha": row["sourceSha"],
                "planSha256": row["planSha256"], "bundleActivationPlanSha256": self.bundle_hash,
                "killSwitchSha256": HOLD, "issuedAt": 1_000, "expiresAt": 900_000,
            })
        # The upstream admission validates each permit; this test exercises the
        # binding from those exact bytes into the new env files and marker.
        with (patch.object(successor, "candidate_authority_source", return_value=b"reviewed immutable source"),
              patch.object(gate, "build_common_kill_switch_overlay", return_value=b"common overlay"),
              patch.object(gate, "build_v96_kill_switch_overlay", return_value=b"v96 overlay")):
            marker, documents = successor.render_six_authorities(BUNDLE, self.bundle_hash, permits, 2_000)
            self.assertEqual(json.loads(marker)["executionPlanSha256"], self.bundle_hash)
            self.assertEqual(json.loads(marker)["killSwitchSha256"], HOLD)
            for row in BUNDLE["runners"]:
                runner = row["runner"]
                paths = gate._permit_locations(runner, row["sourceSha"])
                self.assertEqual(documents[runner][paths["permit"]], permits[runner])
                self.assertIn(row["planSha256"].encode(), documents[runner][paths["env"]])
                self.assertIn(row["sourceSha"].encode(), documents[runner][paths["env"]])
                self.assertEqual(paths["v96_overlay"] in documents[runner], runner in gate.V96_PERMIT_RUNNERS)
            with self.assertRaisesRegex(ValueError, "BUNDLE_ACTIVATION_PERMIT_MISMATCH"):
                successor.render_six_authorities(BUNDLE, "0" * 64, permits, 2_000)


if __name__ == "__main__":
    unittest.main()
