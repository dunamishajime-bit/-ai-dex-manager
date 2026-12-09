import copy
from pathlib import Path, PurePosixPath
import sys
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts/ops/deploy"))
import disdex_v4_budget_protocol_recovery as mod


class BudgetProtocolRecovery(unittest.TestCase):
    def setUp(self):
        release = PurePosixPath(mod.RELEASE.as_posix())
        self.configs = {
            mod.V4_CONFIG: (
                f"[Unit]\nRequires={mod.BROKER}\n\n[Service]\n"
                f"BindReadOnlyPaths={release}/deploy/v4-staged-overlay/files/lib/{mod.BUDGET}.src:{release}/lib/{mod.BUDGET}\n"
                "BindReadOnlyPaths=/existing:/existing\n"
            ).encode(),
            mod.BROKER_CONFIG: b"[Service]\nRestrictAddressFamilies=AF_UNIX\n",
        }
        self.data = {mod.BUDGET: b"budget", mod.PROXY: b"proxy"}
        self.directory = PurePosixPath("/opt/v4", "f" * 40)

    def test_runner_and_broker_bind_one_identical_readonly_protocol(self):
        release = PurePosixPath(mod.RELEASE.as_posix())
        with patch.object(mod, "RELEASE", release):
            configs, artifacts = mod.render(self.configs, self.directory, self.data)
        check = artifacts[self.directory / "sha256sums"].decode()
        for name, raw in self.data.items():
            self.assertIn(mod.gate.sha256(raw), check)
            self.assertEqual(artifacts[self.directory / (name + ".src")], raw)
        proxy_mount = f"BindReadOnlyPaths={self.directory}/{mod.PROXY}.src:{release}/lib/{mod.PROXY}\n".encode()
        for text in configs.values():
            self.assertEqual(text.count(proxy_mount), 1)
            self.assertIn(b"ExecStartPre=/usr/bin/sha256sum --strict --check ", text)
        self.assertIn(b"BindReadOnlyPaths=/existing:/existing\n", configs[mod.V4_CONFIG])
        self.assertIn(b"RestrictAddressFamilies=AF_UNIX\n", configs[mod.BROKER_CONFIG])

    def test_duplicate_old_mount_is_rejected(self):
        self.configs[mod.V4_CONFIG] *= 2
        with patch.object(mod, "RELEASE", PurePosixPath(mod.RELEASE.as_posix())):
            with self.assertRaisesRegex(ValueError, "V4_BUDGET_PROTOCOL_OLD_BIND_CHANGED"):
                mod.render(self.configs, self.directory, self.data)

    def test_only_v4_boot_artifact_digests_change_and_permit_is_preserved(self):
        raw = b"before"
        plan = {"holdSha256": mod.HOLD, "safety": ["peer"], "runners": [
            {"scope": "V52", "artifacts": [["/existing", "unchanged"]]},
            {"scope": mod.SCOPE, "sha": mod.SOURCE, "artifacts": [
                [str(mod.V4_CONFIG), mod.gate.sha256(raw)], ["/permit.order-enable.json", "same"]]},
        ]}
        before = copy.deepcopy(plan)
        newer = mod.new_boot(plan, raw, {mod.V4_CONFIG: b"updated", self.directory / "sha256sums": b"sums"})
        self.assertEqual(plan, before)
        self.assertEqual(newer["runners"][0], before["runners"][0])
        self.assertEqual(newer["safety"], ["peer"])
        self.assertEqual(newer["holdSha256"], mod.HOLD)
        self.assertEqual(dict(newer["runners"][1]["artifacts"])["/permit.order-enable.json"], "same")
        self.assertEqual(dict(newer["runners"][1]["artifacts"])[str(mod.V4_CONFIG)], mod.gate.sha256(b"updated"))

    def test_stale_dropin_digest_is_rejected(self):
        plan = {"runners": [{"scope": mod.SCOPE, "artifacts": [[str(mod.V4_CONFIG), "0" * 64]]}]}
        with self.assertRaisesRegex(ValueError, "V4_BUDGET_PROTOCOL_BOOT_ARTIFACTS_CHANGED"):
            mod.new_boot(plan, b"before", {mod.V4_CONFIG: b"updated"})

    def test_peer_process_identity_cannot_change(self):
        before = {"V52": {"ActiveState":"active", "SubState":"running", "MainPID":"12", "NRestarts":"0"}}
        after = copy.deepcopy(before)
        after["V52"]["MainPID"] = "13"
        with self.assertRaisesRegex(ValueError, "V4_BUDGET_PROTOCOL_PEER_CHANGED"):
            mod.verify_unchanged_peers(before, after)

    def test_protected_preflight_invokes_the_exact_staged_root_executor(self):
        from contextlib import nullcontext
        import json
        import shlex
        from unittest.mock import Mock
        import disdex_v4_budget_protocol_action as action

        candidate, patch_sha = "1" * 40, "2" * 40
        stage = "/tmp/disdex-v4-repair.X1Y2Z3K4"
        content = b"reviewed fixture"
        sha = mod.gate.sha256(content)
        plan = {"ordersEnabled": True, "operation": mod.MODE, "sourceSha": mod.SOURCE,
                "patchSourceSha": patch_sha, "filesSha256": {name: sha for name in mod.FILES},
                "executorsSha256": {mod.EXECUTOR: sha}}
        raw = json.dumps(plan).encode()
        charter = action.CHARTERS[action.BUNDLE_GOAL]
        campaign = {key: charter[key] for key in ("kind", "scope", "subject", "operation")}
        campaign.update(ordersEnabled=True, runtimeSourceSha=mod.SOURCE,
                        goalFingerprint=charter["fingerprint"], executionPlanSha256=mod.gate.sha256(raw))

        def read_file(path):
            if path.name == "plan.json":
                return raw
            if path.suffix == ".json":
                return json.dumps(campaign).encode()
            return content

        def git_or_stage(call, **kwargs):
            if call[0] == "git":
                return candidate if kwargs["cwd"].name == "owner-plan-candidate" else patch_sha
            return stage

        env = {
            "GITHUB_REPOSITORY": action.REPO, "GITHUB_REF": "refs/heads/master",
            "GITHUB_ACTOR": "dunamishajime-bit", "GITHUB_EVENT_NAME": "workflow_dispatch",
            "V4_REPAIR_MODE": mod.PREFLIGHT_MODE, "V4_REPAIR_CANDIDATE": candidate,
            "GITHUB_RUN_ID": "100", "V4_REPAIR_CI": "101", "V4_REPAIR_RUNTIME_CI": "102",
            "V4_BUDGET_PROTOCOL_PATCH_CI": "103", "GITHUB_TOKEN": "mock", "DISDEX_OWNER_BRIDGE": "mock",
            "DISDEX_VPS_HOST": action.HOST, "DISDEX_VPS_KEY": "mock", "DISDEX_VPS_KNOWN_HOSTS": "mock",
        }
        prepared = Mock()
        api = Mock(return_value={"ok": True, "approval": {"status": "APPROVED", "goal": charter}})
        with patch.multiple(action, read_regular=read_file, api_json=api, verify_runtime_ci=Mock(),
                            private_write=Mock(), run_root=prepared), \
             patch.object(action.tempfile, "TemporaryDirectory", return_value=nullcontext("/mock")), \
             patch.object(action.subprocess, "check_output", side_effect=git_or_stage), \
             patch.object(action.subprocess, "run") as transport:
            action.execute(env)
        self.assertEqual(api.call_count, 1)
        self.assertEqual(transport.call_count, 4)
        prepared.assert_called_once()
        command = shlex.split(prepared.call_args.args[0][-1])
        self.assertEqual(command[:3], ["python3", "-B", stage + "/" + mod.EXECUTOR])
        self.assertEqual(command[-1], mod.PREFLIGHT_MODE)

    def exercise_install(self, *, fail_cycles=False):
        from contextlib import nullcontext
        from types import SimpleNamespace
        from unittest.mock import Mock

        plan = {"patchSourceSha": "f" * 40}
        cfg = {"holdSha256": mod.HOLD, "runners": [{"scope": mod.SCOPE, "artifacts": [
            [str(mod.V4_CONFIG), mod.gate.sha256(self.configs[mod.V4_CONFIG])]]}]}
        originals = {
            path: ({"mode": 0o444, "uid": 0, "gid": 0, "sha256": mod.gate.sha256(raw)}, raw)
            for path, raw in {**self.configs, mod.BOOT_PATH: mod.gate.canonical(cfg)}.items()
        }
        observed = dict(originals)
        events = []

        def write(path, raw, meta):
            self.assertIn("signature", events)
            observed[path] = ({**meta, "sha256": mod.gate.sha256(raw)}, raw)

        def command(*args):
            if args[0] in ("start", "stop") or args == ("daemon-reload",):
                self.assertIn("signature", events)
            events.append(args)

        def cycles(*_):
            if fail_cycles:
                raise RuntimeError("THREE_CYCLES_MISSING")
            return [1, 2, 3], 4321

        def restore(snapshot, paths, digest, fingerprints, uid):
            self.assertEqual(paths, [mod.V4_CONFIG, mod.BROKER_CONFIG, mod.BOOT_PATH])
            self.assertEqual(set(fingerprints), set(originals))
            self.assertEqual(digest, "snapshot-digest")
            self.assertEqual(uid, 0)
            observed.update(originals)

        def capture(snapshot, paths, uid):
            self.assertEqual(paths, [mod.V4_CONFIG, mod.BROKER_CONFIG, mod.BOOT_PATH])
            self.assertEqual(uid, 0)
            return "snapshot-digest"

        broker = {"ActiveState": "active", "SubState": "running", "MainPID": "123", "NRestarts": "0"}
        fake_boot = SimpleNamespace(
            sysctl=command, verify_units=lambda *_: {mod.SCOPE: {"OrderPermitCurrent": True}},
            now=lambda: 1000, run_state=lambda *_: broker,
        )
        receipt = Mock()
        def no_existing_artifact(_):
            return False

        with patch.multiple(
            mod, RELEASE=PurePosixPath(mod.RELEASE.as_posix()), boot=fake_boot,
            read_known_file=lambda p, _: observed[p], restore_one=write, restore_known_files=restore,
            start_proof=Mock(), renewal_lease=lambda *_: nullcontext(Mock(assert_held=Mock())), capture_known_files=capture,
            quiescent=lambda *_: True, wait_broker=lambda *_: broker, observe_cycles=cycles,
            verify_unchanged_peers=Mock(), verify_runtime_permit=Mock(), verify_shared_safety=Mock(), emit=receipt,
        ), patch.object(Path, "mkdir"), patch.object(Path, "exists", no_existing_artifact), \
                patch.object(mod.gate, "trusted_dir"), patch.object(mod.gate, "install_exact"):
            if fail_cycles:
                with self.assertRaisesRegex(RuntimeError, "THREE_CYCLES_MISSING"):
                    mod.install(plan, self.data, originals, cfg, {}, "42", lambda: events.append("signature"))
                self.assertEqual(observed, originals)
                self.assertNotIn(("start", mod.UNIT), events[events.index(("stop", mod.UNIT)):])
                receipt.assert_not_called()
            else:
                mod.install(plan, self.data, originals, cfg, {}, "42", lambda: events.append("signature"))
                self.assertEqual(events.count(("start", mod.UNIT)), 1)
                self.assertEqual(receipt.call_args.kwargs["cycles"], [1, 2, 3])
                self.assertNotEqual(observed[mod.BOOT_PATH], originals[mod.BOOT_PATH])

    def test_install_transaction_hands_off_only_after_root_authorization(self):
        self.exercise_install()

    def test_failure_after_launch_restores_exact_baseline_without_restarting_old_v4(self):
        self.exercise_install(fail_cycles=True)
