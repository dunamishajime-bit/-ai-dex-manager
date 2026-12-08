import copy
import json
from pathlib import Path
import sys
import unittest
from unittest.mock import Mock, patch

DEPLOY = Path(__file__).resolve().parents[1] / "scripts/ops/deploy"
sys.path.insert(0, str(DEPLOY))
import disdex_v4_budget_repair_live as mod


class V4BudgetRepairTests(unittest.TestCase):
    def test_single_v4_selected_other_six_boot_rows_unchanged(self):
        rows = [{"scope": scope, "sha": mod.OLD if scope == mod.SCOPE else "1" * 40,
                 "unit": mod.OLD_UNIT if scope == mod.SCOPE else scope,
                 "artifacts": [[f"/example/{scope}", "1" * 64]]} for scope in mod.boot.TAGS]
        original = {"runners": rows, "holdSha256": mod.HOLD}
        saved = copy.deepcopy(original)
        predecessor, peers = mod.split_boot(original)
        self.assertEqual(predecessor["scope"], mod.SCOPE)
        self.assertEqual(peers["runners"], [row for row in rows if row["scope"] != mod.SCOPE])
        self.assertEqual(saved, original)
        original["runners"].append(rows[0])
        with self.assertRaisesRegex(ValueError, "V4_REPAIR_BOOT_RUNNER_SET_INVALID"):
            mod.split_boot(original)

    def test_target_source_exact_for_time37_files(self):
        old = mod.v4_public_paths(mod.OLD)
        new = mod.v4_public_paths(mod.SOURCE)
        self.assertEqual(old.keys(), new.keys())
        self.assertEqual({key for key in old if old[key] != new[key]}, {"refreshLease", "time37"})
        with self.assertRaisesRegex(ValueError, "CAPACITY_V4_AUTHORITY_SOURCE_INVALID"):
            mod.v4_public_paths("f" * 40)

    def test_peer_bundle_members_never_receive_new_plans_or_shas(self):
        rows = [{"runner": name, "sourceSha": "1" * 40, "planSha256": "1" * 64}
                for name in mod.gate.RUNNER_SPECS]
        old = {"runners": copy.deepcopy(rows)}
        for row in rows:
            name = row["runner"]
            row.update(previousSourceSha=row["sourceSha"], operation=mod.gate.RUNNER_SPECS[name]["operation"], scope=name)
            if name == mod.SCOPE:
                row.update(sourceSha=mod.SOURCE, planSha256=mod.CHILD_PLAN)
        bundle = dict(schema="STABLE4_RUNNER_BUNDLE_MANIFEST_V1", sourceSha=mod.SOURCE, scope=mod.gate.BUNDLE_SCOPE, operation=mod.gate.BUNDLE_OPERATION,
                      preparationOnly=True, ordersEnabled=True, globalHoldSha256=mod.HOLD, runners=rows)
        def run():
            raw = json.dumps(bundle).encode()
            with patch.object(mod, "BUNDLE", mod.gate.sha256(raw)):
                return mod.validate_bundle(raw, old)
        self.assertEqual(run(), bundle)
        peer = next(row for row in rows if row["runner"] != mod.SCOPE)
        peer["planSha256"] = "a" * 64
        with self.assertRaisesRegex(ValueError, "V4_REPAIR_PEER_AUTHORITY_CHANGED"):
            run()

    def test_rollback_rejects_possible_committed_authority_before_service_change(self):
        obj = object.__new__(mod.Repair)
        obj.committed = True
        with patch.object(mod.gate, "systemctl") as ctl:
            with self.assertRaisesRegex(ValueError, "V4_REPAIR_ROLLBACK_REQUIRES_AUDIT"):
                obj.rollback(Mock())
            ctl.assert_not_called()

    def test_destination_collision_is_detected_before_installs(self):
        obj = object.__new__(mod.Repair)
        obj.mask = Path("/v4-mask")
        obj.locations = {key: Path("/") / key for key in ("permit", "env", "overlay_source", "permit_module")}
        obj.public = {"time37": Path("/time37"), "refreshLease": Path("/lease")}
        obj.units = {Path("/new-test-unit.service"): b"unit"}
        def exists(path):
            return path == obj.locations["permit"]
        with (patch.object(mod.gate, "_validate_candidate_source_for_readiness"),
              patch.object(mod, "immutable_bytes", return_value=b"source"),
              patch.object(mod, "read_known_file", return_value=({"mode": 0o444, "gid": 1000}, b"source")),
              patch.object(mod, "quiescent", return_value=True),
              patch.object(mod.boot, "sysctl", side_effect=["enabled", "active"]),
              patch.object(Path, "exists", exists), patch.object(Path, "is_symlink", return_value=False)):
            with self.assertRaisesRegex(ValueError, "V4_REPAIR_DESTINATION_EXISTS"):
                obj.confirm_release()


if __name__ == "__main__":
    unittest.main()
