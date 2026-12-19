import json
import stat
from pathlib import Path, PurePosixPath
import sys
from types import SimpleNamespace
import unittest
from unittest.mock import patch

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import disdex_aster_capacity_unit_plan as unit_plan
from disdex_aster_capacity_unit_plan import CACHE, build_next_pins, render_hype_cache, render_v4_cache, rebase_unit_file
import disdex_runner_scoped_order_enable as gate


class UnitPlanTests(unittest.TestCase):
    def test_namespace_inventory_resolves_shared_template_instance_and_optional_paths(self):
        sha = 'a' * 40
        unit = 'disdex-fet-brk48@' + sha + '.service'
        shared = unit_plan.SYSTEMD / 'disdex-fet-brk48@.service'
        raw = b'[Service]\nReadWritePaths=/var/lib/disdex/stable4-dd30-monitor/%i/fet -/optional\nBindReadOnlyPaths=/planned/overlay:/release/module\n'
        with patch.object(Path, 'read_bytes', return_value=raw):
            paths = unit_plan.namespace_sources({'FET': (sha, unit)}, {}, {shared: 'digest'})
        self.assertEqual(paths, {Path('/var/lib/disdex/stable4-dd30-monitor') / sha / 'fet', Path('/planned/overlay')})

    def test_missing_namespace_paths_must_be_explicitly_prepared_and_present_before_start(self):
        missing = Path('/planned/overlay')
        with (patch.object(unit_plan, 'namespace_sources', return_value={missing}),
              patch.object(Path, 'exists', return_value=False)):
            unit_plan.verify_namespace_sources({}, {}, {}, planned_files={missing})
            with self.assertRaisesRegex(ValueError, 'CAPACITY_NAMESPACE_SOURCE_MISSING'):
                unit_plan.verify_namespace_sources({}, {}, {})

    def test_namespace_directories_are_only_the_three_exact_peer_sandboxes(self):
        inputs = {'releases': {'peers': {'sha': gate.CAPACITY_V52_SOURCE_SHA}}}
        paths = unit_plan.runtime_namespace_directories(inputs)
        self.assertEqual({p.name for p in paths}, {'fet', 'pengu', 'idle'})
        self.assertEqual({p.parent.name for p in paths}, {gate.CAPACITY_V52_SOURCE_SHA})

    def test_fet_timeout_release_has_only_its_fet_namespace(self):
        source = unit_plan.FET_TIMEOUT_SOURCE
        inputs = {'releases': {'peers': {'sha': source}}, 'namespaceScopes': ['fet']}
        self.assertEqual(unit_plan.runtime_namespace_directories(inputs), {unit_plan.MONITOR_ROOT / source / 'fet'})
        with self.assertRaisesRegex(ValueError, 'CAPACITY_NAMESPACE_SCOPE_NOT_APPROVED'):
            unit_plan.runtime_namespace_directories({**inputs, 'namespaceScopes': ['fet', 'idle']})

    def test_existing_namespace_paths_are_checked_without_reownership_or_reset(self):
        inputs = {'releases': {'peers': {'sha': gate.CAPACITY_V52_SOURCE_SHA}}}
        def metadata(path):
            owner, mode = (0, 0o755) if path.name == gate.CAPACITY_V52_SOURCE_SHA else (1000, 0o700)
            return SimpleNamespace(st_uid=owner, st_gid=owner, st_mode=stat.S_IFDIR | mode)
        with (patch.object(gate, 'trusted_dir'), patch.object(Path, 'exists', return_value=True),
              patch.object(Path, 'is_symlink', return_value=False),
              patch.object(Path, 'resolve', autospec=True, side_effect=lambda p: p),
              patch.object(Path, 'lstat', autospec=True, side_effect=metadata),
              patch.object(Path, 'mkdir') as mkdir):
            unit_plan.prepare_runtime_namespace_directories(inputs)
            mkdir.assert_not_called()
        with (patch.object(gate, 'trusted_dir'), patch.object(Path, 'exists', return_value=False),
              patch.object(Path, 'is_symlink', return_value=True),
              patch.object(Path, 'lstat', return_value=metadata(Path('fet'))),
              patch.object(Path, 'resolve', autospec=True, side_effect=lambda p: p),
              patch.object(Path, 'mkdir') as mkdir):
            with self.assertRaisesRegex(ValueError, 'CAPACITY_NAMESPACE_DIRECTORY_UNTRUSTED'):
                unit_plan.prepare_runtime_namespace_directories(inputs)
            mkdir.assert_not_called()

    def test_preserved_root_configuration_accepts_0644_without_changing_it(self):
        path = unit_plan.SYSTEMD / 'disdex-v12-v4@.service'
        raw = b'[Service]\nType=simple\n'
        metadata = {'uid': 0, 'gid': 0, 'mode': 0o644}
        with patch.object(unit_plan, 'read_known_file', return_value=(metadata, raw)):
            unit_plan.verify_preserved_unit_artifacts({path: gate.sha256(raw)})
        for overrides, body in (({'uid': 1000}, raw), ({'gid': 1000}, raw),
                                ({'mode': 0o664}, raw), ({}, b'changed')):
            with patch.object(unit_plan, 'read_known_file', return_value=({**metadata, **overrides}, body)):
                with self.assertRaisesRegex(ValueError, 'CAPACITY_PRESERVED_CONFIG_CHANGED'):
                    unit_plan.verify_preserved_unit_artifacts({path: gate.sha256(raw)})

    def test_pinned_instance_paths_are_rebased_without_changing_shared_templates(self):
        old, new = "a" * 40, "b" * 40
        systemd = Path("/etc/systemd/system")
        origin = f"disdex-v12-v4@{old}.service"
        target = f"disdex-v12-v4@{new}.service"
        path = systemd / f"{origin}.d" / "zz-stable4-dd30-monitor-only.conf"
        raw = f"WorkingDirectory=/home/deploy/disdex-trading/releases/{old}\n".encode()
        mapped, content = rebase_unit_file(path, raw, origin, target)
        self.assertEqual(mapped, systemd / f"{target}.d" / path.name)
        self.assertEqual(content, raw.replace(old.encode(), new.encode()))
        shared = systemd / "disdex-v12-v4@.service"
        self.assertEqual(rebase_unit_file(shared, raw, origin, target), (shared, raw))
        with self.assertRaisesRegex(ValueError, "CAPACITY_UNIT_ARTIFACT_OUTSIDE_SYSTEMD"):
            rebase_unit_file(Path("/var/lib/disdex") / origin, raw, origin, target)

    def test_cache_switch_is_in_the_actual_sealed_launch_and_is_opt_in(self):
        sha = "a" * 40
        unit = f"disdex-v12-v4@{sha}.service"
        with patch.object(gate, "RELEASE_ROOT", PurePosixPath("/home/deploy/disdex-trading/releases")):
            _, old = gate._live_runtime_contract(runner="V12_V4", source_sha=sha, unit=unit)
            _, new = gate._live_runtime_contract(runner="V12_V4", source_sha=sha, unit=unit, confirmed_bars_cache=True)
        self.assertNotIn("DISDEX_ASTER_SHARED_CLOSED_BARS", old)
        self.assertIn("DISDEX_ASTER_SHARED_CLOSED_BARS=true", new)
        self.assertIn("DISDEX_ASTER_SHARED_CLOSED_BARS_DIR=" + CACHE, new)
        self.assertNotIn("RESERVE_SAFETY_CAPACITY", new)
        self.assertIn("V12_V4_ORDERS_ENABLED=true", new)

    def test_margin_repair_uses_the_canonical_file_inside_the_live_launch(self):
        sha = "a" * 40
        for scope, spec in gate.RUNNER_SPECS.items():
            with self.subTest(scope=scope), patch.object(gate, "RELEASE_ROOT", PurePosixPath("/home/deploy/disdex-trading/releases")):
                unit = spec["unitTemplate"].format(sha=sha) if "unitTemplate" in spec else f"disdex-test@{sha}.service"
                kwargs = {"runner": scope, "source_sha": sha, "unit": unit, "v52_bridge_sha256": "b" * 64}
                before_environment, before = gate._live_runtime_contract(**kwargs)
                environment, actual = gate._live_runtime_contract(**kwargs, canonical_margin_guard=True)
                for assignment in gate.CANONICAL_MARGIN_GUARD_ENV:
                    self.assertNotIn(assignment, before)
                    self.assertIn(assignment, actual)
                    self.assertIn("Environment=" + assignment, environment)
                    actual = actual.replace(" " + assignment, "")
                    environment.remove("Environment=" + assignment)
                self.assertEqual(actual, before)
                self.assertEqual(environment, before_environment)
        before = render_hype_cache(sha, "b" * 64)
        current = render_hype_cache(sha, "b" * 64, canonical_margin_guard=True)
        for field in gate.CANONICAL_MARGIN_GUARD_ENV:
            self.assertIn(field.encode(), current)
            current = current.replace(b" " + field.encode(), b"")
        current = current.replace(b" " + gate.CANONICAL_MARGIN_GUARD_DIR.encode(), b"")
        self.assertEqual(current, before)

    def test_hype_and_v4_keep_dedicated_root_namespaces(self):
        sha = "a" * 40
        result = render_hype_cache(sha, "b" * 64).decode()
        self.assertIn("ExecStart=/usr/bin/env DISDEX_ASTER_SHARED_CLOSED_BARS=true", result)
        self.assertIn("DISDEX_H48_SCOPED_PREACTIVATION=true", result)
        self.assertIn("runtime-public-evidence:/var/lib/disdex/unified-deploy", result)
        v4 = render_v4_cache(sha).decode()
        self.assertIn(f"disdex-v4-rate-budget-broker@{sha}.service", v4)
        self.assertIn("disdex-aster-global-rate-budget.ts.src:", v4)
        self.assertIn("runtime-public-evidence:/var/lib/disdex/unified-deploy", v4)

    def test_candidate_v52_bridge_requires_the_reviewed_manifest_even_before_root_gid_normalization(self):
        source = "6d3fbf99077bddbf7b427c148140cde431217889"
        installed = b"bridge\r\n"
        manifest = {"sourceSha256": {gate.V52_PREORDER_BRIDGE: gate.sha256(b"bridge\n")}}
        raw = gate.canonical(manifest)
        with patch.object(gate, "CAPACITY_V52_MANIFEST_SHA256", gate.sha256(raw)), \
             patch.object(gate, "_bundle_file_metadata", return_value=SimpleNamespace(st_size=100)), \
             patch.object(Path, "read_bytes", return_value=installed), \
             patch.object(gate, "read_json", return_value=(manifest, raw)) as read:
            actual = gate._verified_v52_bridge_sha256(Path(source), allow_bundle_gid_normalization=True)
            self.assertEqual(actual, gate.sha256(installed))
            read.return_value = (manifest, raw + b" ")
            with self.assertRaisesRegex(ValueError, "V52_BUNDLE_MANIFEST_DIGEST_MISMATCH"):
                gate._verified_v52_bridge_sha256(Path(source), allow_bundle_gid_normalization=True)

    def test_broker_projection_checks_exact_digest_for_a_read_only_root_deploy_file(self):
        from stat import S_IFREG

        template = b"[Service]\n"
        metadata = SimpleNamespace(st_mode=S_IFREG | 0o444, st_uid=0, st_gid=1000)
        with patch.object(unit_plan, "V4_BROKER", gate.sha256(template)), \
             patch.object(Path, "lstat", return_value=metadata), \
             patch.object(Path, "resolve", autospec=True, side_effect=lambda p: p), \
             patch.object(Path, "read_bytes", return_value=template) as read:
            self.assertEqual(unit_plan.read_broker_template(Path("bounded.service")), template)
            read.return_value = template + b"# unexpected"
            with self.assertRaisesRegex(ValueError, "CAPACITY_V4_BROKER_TEMPLATE_CHANGED"):
                unit_plan.read_broker_template(Path("bounded.service"))

    def test_pin_transition_updates_exactly_seven_runners_and_preserves_the_rollback_bytes(self):
        current = json.loads((HERE / "stable4-pinned-restart-20261208.json").read_bytes())
        pins = {"schema": "disdex-runner-pins/v1", "target": "professional-dismanager.net", "runners": {
            row["scope"]: {"sha": row["pin"][0], "serviceUnit": row["pin"][1], "stopOwner": "original",
                           "h48TimeOnly": True} for row in current["runners"]
        }}
        pins["runners"]["MARGIN_GUARD"] = {"sha": "c" * 40, "serviceUnit": "margin.service"}
        targets = {row["scope"]: ("a" * 40, row["unit"].replace(row["sha"], "a" * 40))
                   for row in current["runners"]}
        prior = gate.canonical(pins)
        result = json.loads(build_next_pins(prior, current, targets))
        self.assertEqual(result["runners"]["MARGIN_GUARD"], pins["runners"]["MARGIN_GUARD"])
        self.assertEqual(result["runners"]["HYPE_TREND_LONG"]["h48TimeOnly"], False)
        self.assertEqual(pins["runners"]["HYPE_TREND_LONG"]["h48TimeOnly"], True)
        for scope, (sha, service) in targets.items():
            row = result["runners"][scope]
            self.assertEqual([row["sha"], row["serviceUnit"]], [sha, service])
            self.assertEqual(row["stopOwner"], "original")
        del targets["V52"]
        with self.assertRaisesRegex(ValueError, "CAPACITY_TARGET_PIN_SCOPE_INVALID"):
            build_next_pins(prior, current, targets)


if __name__ == "__main__":
    unittest.main()
