"""Offline production-boundary tests; no network, mail, systemd, or trading calls."""
import contextlib
import importlib.util
import io
import json
from pathlib import Path
import sys
import tarfile
import tempfile
from types import SimpleNamespace
import unittest
from unittest.mock import patch

MODULE = Path(__file__).resolve().parents[1] / "scripts/ops/deploy/disdex_trade_fill_notifications_install.py"
spec = importlib.util.spec_from_file_location("notification_install", MODULE)
install = importlib.util.module_from_spec(spec)
spec.loader.exec_module(install)


def archive(additions=(), omit=()):
    buffer = io.BytesIO()
    with tarfile.open(fileobj=buffer, mode="w") as output:
        for name in sorted(install.REQUIRED - set(omit)):
            member = tarfile.TarInfo(name)
            member.size = 2
            output.addfile(member, io.BytesIO(b"{}"))
        for member in additions:
            output.addfile(member, io.BytesIO(b"x" * member.size) if member.isreg() else None)
    buffer.seek(0)
    return tarfile.open(fileobj=buffer, mode="r")


@contextlib.contextmanager
def predecessor_fixture():
    with tempfile.TemporaryDirectory() as directory:
        root = Path(directory)
        trading, systemd = root / "trading", root / "systemd"
        release = trading / "notification-releases" / install.UPGRADE_FROM
        release.mkdir(parents=True)
        marker = release / ".disdex-release-sha"
        marker.write_text(install.UPGRADE_FROM + "\n")
        override = systemd / (install.NOTIFIER + ".service.d/~~~~trade-fill-recovery.conf")
        with patch.object(install, "TRADING", trading), patch.object(install, "SYSTEMD", systemd), \
             patch.object(install, "OVERRIDE", override), patch.object(install, "protected"):
            expected = install.service_files(release, Path("/usr/bin/node"))
            for path, content in expected.items():
                path.parent.mkdir(parents=True, exist_ok=True)
                path.write_bytes(content)
                path.chmod(0o644)
            states = {
                install.RECOVERY + suffix: {"LoadState": "loaded", "FragmentPath": str(systemd / (install.RECOVERY + suffix)),
                    "DropInPaths": "", "NeedDaemonReload": "no", "ActiveState": "active", "UnitFileState": "enabled"}
                for suffix in (".service", ".timer")
            }
            states[install.NOTIFIER + ".timer"] = {"ActiveState": "active", "UnitFileState": "enabled"}
            states[install.NOTIFIER + ".service"] = {"WorkingDirectory": str(release), "DropInPaths": str(override), "NeedDaemonReload": "no"}
            with patch.object(install, "properties", side_effect=lambda unit, fields: states[unit]):
                yield SimpleNamespace(root=root, systemd=systemd, marker=marker, expected=expected,
                                      states=states, override=override)


class RetainedConsumerRecovery(unittest.TestCase):
    def test_exact_consumer_retained_by_rollback_is_accepted(self):
        with predecessor_fixture() as fixture:
            consumer = fixture.marker.parent.parent / install.RETAINED_CONSUMER
            consumer.mkdir()
            (consumer / ".disdex-release-sha").write_text(install.RETAINED_CONSUMER + "\n")
            config = install.service_files(consumer, Path("/usr/bin/node"))[fixture.override]
            fixture.override.write_bytes(config)
            fixture.states[install.NOTIFIER + ".service"]["WorkingDirectory"] = str(consumer)
            actual = install.notification_predecessor(Path("/usr/bin/node"))
            self.assertEqual(actual[fixture.override], config)
            fixture.override.write_bytes(config + b"unknown")
            with self.assertRaisesRegex(RuntimeError, "PREDECESSOR_CONFIG_CHANGED"):
                install.notification_predecessor(Path("/usr/bin/node"))


class ArchiveBoundary(unittest.TestCase):
    def test_complete_regular_bundle_is_accepted(self):
        with archive() as bundle:
            self.assertEqual(len(install.validate_members(bundle)), len(install.REQUIRED))

    def test_traversal_absolute_duplicate_and_unexpected_files_are_rejected(self):
        for name in ("../outside", "/tmp/outside", "lib/../../outside", "lib\\outside", "package.json", "scripts/orders.py"):
            with self.subTest(name=name), archive([tarfile.TarInfo(name)]) as bundle:
                with self.assertRaisesRegex(RuntimeError, "NOTIFICATION_ARCHIVE_(PATH|SCOPE)"):
                    install.validate_members(bundle)

    def test_symlink_hardlink_device_rejected(self):
        for kind in (tarfile.SYMTYPE, tarfile.LNKTYPE, tarfile.CHRTYPE):
            member = tarfile.TarInfo("lib/unsafe")
            member.type, member.linkname = kind, "/etc/disdex"
            with self.subTest(kind=kind), archive([member]) as bundle:
                with self.assertRaisesRegex(RuntimeError, "ARCHIVE_LINK_OR_DEVICE"):
                    install.validate_members(bundle)

    def test_missing_production_entrypoint_rejected(self):
        with archive(omit=["scripts/ops/root/disdex-trade-fill-recovery.ts"]) as bundle:
            with self.assertRaisesRegex(RuntimeError, "ARCHIVE_REQUIRED_FILE"):
                install.validate_members(bundle)

    def test_declared_archive_size_is_bounded_before_extract(self):
        member = tarfile.TarInfo("lib/big.ts")
        member.size = 101 * 1024 * 1024
        class FakeArchive:
            def getmembers(self):
                return [member]
        with self.assertRaisesRegex(RuntimeError, "ARCHIVE_LIMIT"):
            install.validate_members(FakeArchive())


class ReleaseWorkingDirectory(unittest.TestCase):
    def test_apply_leaves_order_read_retries_to_the_active_timer(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            stage, trading, deps, queue, systemd = [root / name for name in
                ("stage", "trading", "dependencies", "queue", "systemd")]
            for path in (stage, trading, deps, queue, systemd):
                path.mkdir()
            for name in ("state.json", "inbox.jsonl", "recovery-state.json"):
                (queue / name).write_bytes(b"{}")
            archive_path = stage / "runtime.tgz"
            with tarfile.open(archive_path, "w:gz") as bundle:
                for name in sorted(install.REQUIRED):
                    payload = json.dumps({"baselineAt": install.BASELINE}).encode() if name == install.CONFIG else b"{}"
                    member = tarfile.TarInfo(name)
                    member.size = len(payload)
                    bundle.addfile(member, io.BytesIO(payload))
            args = SimpleNamespace(stage=str(stage), archive_sha256=install.digest(archive_path),
                                   source_sha="b" * 40, boot_plan_sha256="c" * 64)
            release = trading / "notification-releases" / args.source_sha
            override = systemd / "notifier.conf"
            original_fullmatch = install.re.fullmatch
            stage_pattern = r"/var/lib/disdex/unified-deploy/trade-fill-notifications/[0-9]+"
            def accept_fixture_stage(pattern, value):
                return (pattern == stage_pattern and value == str(stage)) or original_fullmatch(pattern, value)
            def prevent_forced_order_read(*parts, **_):
                if parts == ("start", install.RECOVERY + ".service"):
                    raise RuntimeError("ORDER_READ_RETRY")
            ready = {"ExecStart": str(release / install.CONFIG), "DropInPaths": "",
                     "Result": "success", "ActiveState": "active"}
            with patch.object(install, "TRADING", trading), patch.object(install, "QUEUE", queue), \
                 patch.object(install, "SYSTEMD", systemd), patch.object(install, "OVERRIDE", override), \
                 patch.object(install, "protected"), patch.object(install, "snapshot", return_value={}), \
                 patch.object(install.re, "fullmatch", side_effect=accept_fixture_stage), \
                 patch.object(install, "notification_predecessor", return_value={}), \
                 patch.object(install, "properties", return_value=ready), patch.object(install, "wait_inactive"), \
                 patch.object(install, "command") as command, \
                 patch.object(install, "systemctl", side_effect=prevent_forced_order_read) as systemctl:
                install.apply_release(args, {}, Path("/usr/bin/node"), deps, install.time.monotonic())
            self.assertIn("--inspect-only", command.call_args.args[0])
            self.assertIn(("enable", "--now", install.RECOVERY + ".timer"),
                          [call.args for call in systemctl.call_args_list])
            self.assertTrue((stage / "applied.json").is_file())
            self.assertEqual((queue / "recovery-state.json").read_bytes(), b"{}")

    def test_command_pins_child_working_directory_without_changing_parent(self):
        before = Path.cwd()
        with tempfile.TemporaryDirectory() as directory:
            release = Path(directory)
            actual = install.command([sys.executable, "-c", "import os; print(os.getcwd())"], cwd=release)
            self.assertEqual(Path(actual), release.resolve())
        self.assertEqual(Path.cwd(), before)

    def test_apply_inspects_from_release_before_any_service_cutover(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            stage, trading, deps = (root / name for name in ("stage", "trading", "dependencies"))
            for path in (stage, trading, deps):
                path.mkdir()
            archive_path = stage / "runtime.tgz"
            with tarfile.open(archive_path, "w:gz") as bundle:
                for name in sorted(install.REQUIRED):
                    payload = json.dumps({"baselineAt": install.BASELINE}).encode() if name == install.CONFIG else b"{}"
                    member = tarfile.TarInfo(name)
                    member.size = len(payload)
                    bundle.addfile(member, io.BytesIO(payload))
            args = SimpleNamespace(stage=str(stage), archive_sha256=install.digest(archive_path), source_sha="a" * 40)
            release = trading / "notification-releases" / args.source_sha
            real_fullmatch = install.re.fullmatch
            def fixture_stage_match(pattern, value):
                if pattern == r"/var/lib/disdex/unified-deploy/trade-fill-notifications/[0-9]+" and value == str(stage):
                    return True
                return real_fullmatch(pattern, value)
            with patch.object(install, "TRADING", trading), patch.object(install, "protected"), \
                 patch.object(install.re, "fullmatch", side_effect=fixture_stage_match), \
                 patch.object(install, "service_files", return_value={root / "new-service": b"new"}), \
                 patch.object(install, "properties", return_value={"LoadState": "not-found"}), \
                 patch.object(install, "command", side_effect=RuntimeError("INSPECT_REACHED")) as command, \
                 patch.object(install, "systemctl") as systemctl:
                with self.assertRaisesRegex(RuntimeError, "INSPECT_REACHED"):
                    install.apply_release(args, {}, Path("/usr/bin/node"), deps, 0)
            command.assert_called_once()
            self.assertIn("--inspect-only", command.call_args.args[0])
            self.assertEqual(command.call_args.kwargs["cwd"], release)
            systemctl.assert_not_called()
            self.assertFalse((stage / "notification-backup").exists())


class RecoveryRollback(unittest.TestCase):
    def test_collector_failure_keeps_compatible_consumer_and_never_rewinds_queue(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            override, service, timer, spool = [root / name for name in ("notifier.conf", "recovery.service", "recovery.timer", "inbox.jsonl")]
            for p in (override, service, timer):
                p.write_bytes(b"configuration")
            spool.write_bytes(b'{"orderStatus":"CANCELED"}\n')
            with patch.object(install, "OVERRIDE", override), patch.object(install, "systemctl") as sysctl, patch.object(install, "wait_inactive"):
                result = install.rollback([override, service, timer], True)
            self.assertEqual(result, "COMPATIBLE_CONSUMER_RETAINED")
            self.assertTrue(override.exists())
            self.assertFalse(service.exists())
            self.assertFalse(timer.exists())
            self.assertEqual(spool.read_bytes(), b'{"orderStatus":"CANCELED"}\n')
            self.assertEqual([c.args for c in sysctl.call_args_list], [
                ("disable", "--now", install.RECOVERY + ".timer"), ("daemon-reload",),
                ("start", install.NOTIFIER + ".timer")])

    def test_before_collector_start_all_new_notification_config_can_be_removed(self):
        with tempfile.TemporaryDirectory() as directory:
            paths = [Path(directory) / name for name in ("notifier.conf", "recovery.service", "recovery.timer")]
            for p in paths:
                p.write_bytes(b"new")
            with patch.object(install, "OVERRIDE", paths[0]), patch.object(install, "systemctl") as sysctl, patch.object(install, "wait_inactive") as wait:
                self.assertEqual(install.rollback(paths, False), "NOTIFICATION_CONFIG_RESTORED")
            self.assertTrue(all(not p.exists() for p in paths))
            wait.assert_not_called()
            self.assertEqual([c.args for c in sysctl.call_args_list], [("daemon-reload",), ("start", install.NOTIFIER + ".timer")])

    def test_busy_notifier_is_not_killed_to_force_a_cutover(self):
        with patch.object(install, "properties", return_value={"ActiveState": "active"}), \
             patch.object(install.time, "monotonic", side_effect=[0, 61]), patch.object(install, "systemctl") as sysctl:
            with self.assertRaisesRegex(RuntimeError, "NOTIFICATION_SERVICE_BUSY"):
                install.wait_inactive(install.NOTIFIER + ".service")
        sysctl.assert_not_called()


class NotificationUpgrade(unittest.TestCase):
    def test_exact_known_predecessor_is_accepted(self):
        with predecessor_fixture() as fixture:
            self.assertEqual(install.notification_predecessor(Path("/usr/bin/node")), fixture.expected)

    def test_partial_installation_is_rejected(self):
        with predecessor_fixture() as fixture:
            next(iter(fixture.expected)).unlink()
            with self.assertRaisesRegex(RuntimeError, "PARTIAL_NOTIFICATION_INSTALL"):
                install.notification_predecessor(Path("/usr/bin/node"))

    def test_changed_config_and_different_release_marker_are_rejected(self):
        with predecessor_fixture() as fixture:
            fixture.override.write_bytes(fixture.expected[fixture.override] + b"# changed\n")
            with self.assertRaisesRegex(RuntimeError, "PREDECESSOR_CONFIG_CHANGED"):
                install.notification_predecessor(Path("/usr/bin/node"))
        with predecessor_fixture() as fixture:
            fixture.marker.write_text("f" * 40 + "\n")
            with self.assertRaisesRegex(RuntimeError, "PREDECESSOR_MARKER_CHANGED"):
                install.notification_predecessor(Path("/usr/bin/node"))

    def test_recovery_dropins_are_rejected(self):
        with predecessor_fixture() as fixture:
            directory = fixture.systemd / (install.RECOVERY + ".service.d")
            directory.mkdir()
            (directory / "override.conf").write_text("[Service]\n")
            with self.assertRaisesRegex(RuntimeError, "RECOVERY_DROPINS"):
                install.notification_predecessor(Path("/usr/bin/node"))

    def test_both_predecessor_timers_must_be_enabled_and_active(self):
        for unit in (install.RECOVERY + ".timer", install.NOTIFIER + ".timer"):
            for key, value in (("ActiveState", "inactive"), ("UnitFileState", "disabled")):
                with self.subTest(unit=unit, key=key), predecessor_fixture() as fixture:
                    fixture.states[unit][key] = value
                    with self.assertRaisesRegex(RuntimeError, "PREDECESSOR_TIMER_CHANGED"):
                        install.notification_predecessor(Path("/usr/bin/node"))

    def test_only_the_verified_v4_override_can_be_replaced_and_rolled_back(self):
        with predecessor_fixture() as fixture:
            directory = fixture.systemd / (install.RECOVERY + ".service.d")
            directory.mkdir()
            override = directory / install.LEGACY_RECOVERY_OVERRIDE_NAME
            override.write_bytes(b"verified predecessor override")
            override.chmod(0o644)
            legacy_config = fixture.root / "legacy-config.json"
            legacy_config.write_bytes(b"verified predecessor config")
            fixture.states[install.RECOVERY + ".service"]["DropInPaths"] = str(override)
            with patch.object(install, "LEGACY_RECOVERY_CONFIG", legacy_config), \
                 patch.object(install, "LEGACY_RECOVERY_CONFIG_SHA", install.digest(legacy_config)), \
                 patch.object(install, "LEGACY_RECOVERY_OVERRIDE_SHA", install.digest(override)):
                predecessor = install.notification_predecessor(Path("/usr/bin/node"))
                self.assertEqual(predecessor[override], override.read_bytes())
                legacy_config.write_bytes(b"changed predecessor config")
                with self.assertRaisesRegex(RuntimeError, "PREDECESSOR_CONFIG_CHANGED"):
                    install.notification_predecessor(Path("/usr/bin/node"))
            override.unlink()
            with patch.object(install, "systemctl"), patch.object(install, "wait_inactive"):
                install.rollback([override], False, predecessor)
            self.assertEqual(override.read_bytes(), b"verified predecessor override")

    def test_effective_consumer_override_must_still_be_the_known_last_dropin(self):
        with predecessor_fixture() as fixture:
            fixture.states[install.NOTIFIER + ".service"]["DropInPaths"] += " /unapproved.conf"
            with self.assertRaisesRegex(RuntimeError, "PREDECESSOR_CONSUMER_CHANGED"):
                install.notification_predecessor(Path("/usr/bin/node"))

    def test_upgrade_rollback_restores_old_recovery_and_timers(self):
        for collector_started in (False, True):
            with self.subTest(collector_started=collector_started), predecessor_fixture() as fixture:
                for path in fixture.expected:
                    path.write_bytes(b"new configuration")
                spool = fixture.root / "inbox.jsonl"
                spool.write_bytes(b"unaltered notification queue\n")
                with patch.object(install, "systemctl") as sysctl, patch.object(install, "wait_inactive") as wait:
                    result = install.rollback(list(fixture.expected), collector_started, fixture.expected)
                for path, old in fixture.expected.items():
                    self.assertEqual(path.read_bytes(), b"new configuration" if collector_started and path == fixture.override else old)
                self.assertEqual(spool.read_bytes(), b"unaltered notification queue\n")
                expected_calls = [("stop", install.RECOVERY + ".timer")]
                if not collector_started:
                    expected_calls.append(("stop", install.NOTIFIER + ".timer"))
                expected_calls.extend([("daemon-reload",), ("start", install.NOTIFIER + ".timer"), ("start", install.RECOVERY + ".timer")])
                self.assertEqual([c.args for c in sysctl.call_args_list], expected_calls)
                self.assertIn(((install.RECOVERY + ".service",), {}), [(c.args, c.kwargs) for c in wait.call_args_list])
                self.assertEqual(result, "PREDECESSOR_RECOVERY_RESTORED_CONSUMER_RETAINED" if collector_started else "PREDECESSOR_RESTORED")


class PreflightBoundary(unittest.TestCase):
    def test_snapshot_accepts_the_installed_plan_artifact_pairs_and_tracks_all_seven_pids(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            boot, shared, trading = (root / name for name in ("boot", "shared", "trading"))
            for p in (boot, shared, trading):
                p.mkdir()
            pins = root / "pins.json"
            pins.write_bytes(b"{}")
            (shared / "kill-switch.json").write_bytes(b"{}")
            release = trading / "releases" / ("a" * 40)
            release.mkdir(parents=True)
            (trading / "current").symlink_to(release)
            (trading / "previous").symlink_to(release)
            rows, states = [], {}
            for i in range(7):
                unit = "runner-%d.service" % i
                artifact = root / unit
                artifact.write_bytes(b"owned config")
                rows.append({"unit": unit, "sha": "a" * 40,
                             "artifacts": [[str(artifact), install.digest(artifact)]]})
                states[unit] = {"ActiveState": "active", "SubState": "running", "MainPID": str(100 + i),
                                "NeedDaemonReload": "no", "WorkingDirectory": str(release),
                                "DropInPaths": "", "FragmentPath": str(artifact)}
            plan = boot / "plan.json"
            plan.write_text(json.dumps({"runners": rows}))
            with patch.object(install, "BOOT", boot), patch.object(install, "SHARED", shared), \
                 patch.object(install, "TRADING", trading), patch.object(install, "PINS", pins), \
                 patch.object(install, "protected"), \
                 patch.object(install, "properties", side_effect=lambda unit, _: states[unit]):
                with self.assertRaisesRegex(RuntimeError, "NOTIFICATION_BOOT_PLAN_CHANGED"):
                    install.snapshot("0" * 64)
                result = install.snapshot(install.digest(plan))
            self.assertEqual(len(result["units"]), 7)
            self.assertEqual({row["MainPID"] for row in result["units"].values()}, {str(100 + i) for i in range(7)})
            self.assertTrue(all(row["artifacts"][0][0] in result["artifacts"] for row in rows))

    def run_preflight(self, snapshots):
        with tempfile.TemporaryDirectory() as directory:
            ops = Path(directory)
            (ops / "deployment-execution.lock").write_bytes(b"existing lock")
            original = {p.name: p.read_bytes() for p in ops.iterdir()}
            with patch.object(install, "OPS", ops), patch.object(install.os, "geteuid", return_value=0), \
                 patch.object(install, "snapshot", side_effect=snapshots), patch.object(install, "protected"), \
                 patch.object(install, "properties", side_effect=lambda unit, _: {"ActiveState": "active" if unit == install.NOTIFIER + ".timer" else "inactive"}), \
                 patch.object(install, "signed_preflight") as signed, \
                 patch.object(install, "dependency_runtime", return_value=(Path("/usr/bin/node"), Path("/dependencies"))), \
                 patch.object(install, "notification_predecessor"), \
                 patch.object(install, "apply_release") as apply, \
                 patch("sys.argv", [str(MODULE), "--mode", "preflight", "--source-sha", "a" * 40,
                                    "--boot-plan-sha256", "b" * 64]), \
                 contextlib.redirect_stdout(io.StringIO()):
                try:
                    install.main()
                finally:
                    apply.assert_not_called()
                    signed.assert_called_once_with()
                    self.assertEqual({p.name: p.read_bytes() for p in ops.iterdir()}, original)

    def test_preflight_reads_only_and_uses_the_existing_signed_preflight(self):
        before = {"units": {"owned.service": {"MainPID": "42"}}}
        self.run_preflight([before, before])

    def test_change_between_signed_preflight_and_lock_is_rejected(self):
        with self.assertRaisesRegex(RuntimeError, "PREFLIGHT_RACE"):
            self.run_preflight([{"units": {}}, {"units": {"changed": {}}}])

    def test_modified_boot_helper_is_rejected_before_execution(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            (root / "restore.py").write_text("print('not trusted')\n")
            with patch.object(install, "BOOT", root), patch.object(install, "protected"), patch.object(install, "command") as command:
                with self.assertRaisesRegex(RuntimeError, "BOOT_PREFLIGHT_SOURCE_CHANGED"):
                    install.signed_preflight()
            command.assert_not_called()


if __name__ == "__main__":
    unittest.main()
