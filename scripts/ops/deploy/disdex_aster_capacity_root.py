"""Official Root entrypoint for the approved coordinated ASTER capacity change."""
import argparse
import fcntl
import json
import os
from pathlib import Path
import select
import signal
import stat
import sys
import time

import disdex_aster_capacity_activation_admission as admission
from disdex_aster_capacity_account_lease import account_lease
from disdex_aster_capacity_boot_plan import render_six_authorities
from disdex_aster_capacity_config_packet import immutable_bytes, sync_directory
from disdex_aster_capacity_joint_approval import authorize_joint_cutover, CHARTERS
from disdex_aster_capacity_lineage import migrate_shared_lineage
from disdex_aster_capacity_native_transition import (
    V4, HYPE, OLD_HYPE, migrate_hype_journal, publish_v4_documents, v4_public_paths,
)
from disdex_aster_capacity_publication import publish_joint_authority
from disdex_aster_capacity_recovery_files import (
    capture_known_files, fingerprints, read_known_file, restore_known_files, restore_one,
)
from disdex_aster_capacity_runner_swap import RunnerCohort, switch_runner_cohort
from disdex_aster_capacity_unit_plan import (verify_preserved_unit_artifacts,
    prepare_runtime_namespace_directories, verify_namespace_sources)
import disdex_v4_scoped_refresh_schedule as refresh
from disdex_owner_approval import acquire_deployment_lock
from disdex_stable4_live_dd_prepare import bind_live_dd_source
import disdex_runner_scoped_order_enable as gate


capacity = admission.capacity
boot = capacity.boot
ROOT = boot.OPS / "aster-capacity-transactions"
SYSTEMD = Path("/etc/systemd/system")
STATE_ROOTS = tuple(Path("/var/lib/disdex") / name for name in (
    "v12-v4", "fet-brk48-residual", "idle-priority", "quality102-causal-v1",
    "pengu-dual-ls-v2", "v52-aster-only", "hype-h48/live/" + OLD_HYPE, "hype-h48/live/" + HYPE,
))
COMMIT_LOCK_REASONS = {
    "PENGU_V8": "Another PENGU Dual LS tick owns the account lock.",
    "QUALITY102_CAUSAL_V1": "Q102 shared account lock is busy or requires review.",
    "IDLE_PRIORITY_SHORT": "IDLE_PRIORITY_SHORT_ACCOUNT_LOCK_BUSY",
}


def emit(phase, **report):
    print(json.dumps({"phase": phase, **report}, sort_keys=True), flush=True)


def safe_error_code(error):
    message = str(error)
    if message.startswith("BOOT_PLAN_RUNTIME_TICK_MISSING:") and message.split(":", 1)[1] in boot.TAGS:
        return message
    prefix = message.split(":", 1)[0]
    return prefix if admission.re.fullmatch(r"[A-Z][A-Z0-9_]+", prefix) else type(error).__name__


def successor_broker():
    return 'disdex-v4-rate-budget-broker@' + V4 + '.service'


def start_signed_refresh(unit):
    """Wait for the existing budget and require an actual new signed refresh."""
    path = refresh.EVIDENCE / "refresh-commit.json"
    before = refresh.root_file(path)
    for attempt in range(3):
        gate.wait_for_aster_rate_budget_quiet()
        try:
            gate.systemctl("start", unit)
        except ValueError as error:
            if attempt == 2 or not str(error).startswith("SYSTEMD_FAILED:start:" + unit + ":"):
                raise
            # The service is signed GET-only and remains outside any new-order
            # authority. Let the current queue drain before its next start.
            emit("V4_SIGNED_REFRESH_START_RETRY", attempt=attempt + 1)
            time.sleep(4 * (attempt + 1))
            continue
        after = refresh.root_file(path)
        commit = json.loads(after)
        gate.require(after != before and commit.get("sha") == V4
                     and commit.get("planSha256") == admission.V4_PLAN
                     and commit.get("ordersEnabled") is False and commit.get("authorizesTrading") is False,
                     "CAPACITY_V4_REFRESH_NOT_CURRENT")
        return


def stop_unused_successor_broker():
    for stem in ('disdex-v12-v4', 'disdex-v12-v4-monitor'):
        state = boot.run_state(stem + '@' + V4 + '.service')
        gate.require(state['MainPID'] == '0' and state['ActiveState'] in ('inactive', 'failed'),
                     'CAPACITY_BROKER_CONSUMER_STILL_ACTIVE')
    unit = successor_broker()
    state = boot.run_state(unit)
    if state['MainPID'] == '0' and state['ActiveState'] in ('inactive', 'failed'):
        return
    pid = int(state['MainPID'])
    gate.require(pid > 0 and state['WorkingDirectory'] == str(gate.RELEASE_ROOT / V4)
                 and (Path('/proc') / str(pid) / 'cwd').resolve() == gate.RELEASE_ROOT / V4
                 and ('/' + unit).encode() in (Path('/proc') / str(pid) / 'cgroup').read_bytes(),
                 'CAPACITY_BROKER_SOURCE_MISMATCH')
    gate.systemctl('stop', unit)
    after = boot.run_state(unit)
    gate.require(after['MainPID'] == '0' and after['ActiveState'] in ('inactive', 'failed'),
                 'CAPACITY_BROKER_STOP_NOT_CONFIRMED')


def recover_dependency(args, inputs_raw, bundle_raw, plan_raw, tokens):
    """Repair only an unused successor dependency; never activate a candidate."""
    inputs = json.loads(inputs_raw)
    current = capacity.read_current(inputs)
    capacity.preflight(inputs)
    admission.six.check_plan(bundle_raw, inputs_raw, current)
    marker = gate.PERMIT_ROOT / 'bundles' / (gate.sha256(bundle_raw) + '.active.json')
    hype = admission.HYPE_AUTHORITY / (HYPE + '.order-enable.json')
    gate.require(all(not p.exists() and not p.is_symlink() for p in (marker, hype)),
                 'CAPACITY_RECOVERY_AUTHORITY_PRESENT')
    authenticate(plan_raw, args, tokens, consume=True)
    with account_lease(inputs['releases']['v4']['previous'], args.run) as lease:
        try:
            lease.assert_held()
            gate._safe_flat_get(gate.RELEASE_ROOT / inputs['releases']['v4']['previous'])
            stop_unused_successor_broker()
            boot.verify_shared(current)
            boot.verify_units(current)
            lease.assert_held()
        finally:
            lease.release()
    emit('JOINT_ROOT_EXECUTION_RESULT', status='CAPACITY_UNUSED_DEPENDENCY_RECOVERED',
         activationPerformed=False, ordersEnabledByRecovery=False,
         ordersSent=0, cancelsSent=0, positionChangesSent=0)


def input_tokens():
    gate.require(select.select([sys.stdin], [], [], 60)[0], "CAPACITY_OWNER_TOKEN_RESPONSE_TIMEOUT")
    line = sys.stdin.buffer.readline(40_001)
    gate.require(0 < len(line) <= 40_000, "CAPACITY_OWNER_TOKEN_RESPONSE_INVALID")
    value = json.loads(line)
    gate.require(isinstance(value, dict) and value.keys() == CHARTERS.keys(), "CAPACITY_JOINT_GOAL_SET_INVALID")
    return {goal: token.encode("ascii") for goal, token in value.items()}


def owner_rows():
    path = admission.six.OWNER_STORE
    meta = path.lstat()
    gate.require(stat.S_ISREG(meta.st_mode) and not path.is_symlink()
                 and meta.st_uid in (0, 1000) and not meta.st_mode & 0o022 and meta.st_size <= 4_000_000,
                 "APPROVAL_STORE_UNTRUSTED")
    value = json.loads(path.read_bytes())
    gate.require(isinstance(value, list) and len(value) <= 10_000, "APPROVAL_STORE_INVALID")
    return value


def authenticate(plan_raw, args, tokens, *, consume=False):
    root = Path(__file__).parent
    plan = json.loads(plan_raw)
    gate.require(plan.get("schema") == "disdex-aster-capacity-joint-cutover/v1"
                 and plan.get("inputsSha256") == gate.sha256(immutable_bytes(root / args.inputs, 0o444))
                 and plan.get("bundleSha256") == gate.sha256(immutable_bytes(root / args.bundle, 0o444))
                 and plan.get("globalHold") == "PRESERVE_ACTIVE"
                 and plan.get("orders") == "PRESERVE_EXACT_SCOPED_AUTHORITY"
                 and plan.get("reserveSafetyCapacity") is False,
                 "CAPACITY_ROOT_PLAN_MISMATCH")
    for name, digest in plan["executorsSha256"].items():
        gate.require(Path(name).name == name and gate.sha256(immutable_bytes(root / name, 0o444)) == digest,
                     "CAPACITY_ROOT_EXECUTOR_MISMATCH")
    campaigns = {}
    for goal, charter in CHARTERS.items():
        raw = immutable_bytes(root / (goal + ".json"), 0o444)
        value = json.loads(raw)
        gate.require(value["goalFingerprint"] == charter["fingerprint"]
                     and value["executionPlanSha256"] == gate.sha256(plan_raw),
                     "CAPACITY_ROOT_CAMPAIGN_MISMATCH")
        campaigns[goal] = gate.sha256(raw)
    return authorize_joint_cutover(owner_rows(), tokens, candidate=args.candidate,
                                   execution_digest=gate.sha256(plan_raw), campaign_digests=campaigns,
                                   run=args.run, ci=args.ci, now=gate._now_ms(), consume=consume)


class Transition:
    def __init__(self, args, report, inputs_raw, bundle_raw):
        self.args, self.report = args, report
        self.inputs, self.bundle = json.loads(inputs_raw), json.loads(bundle_raw)
        self.previous = capacity.read_current(self.inputs)
        self.boot_before = (boot.INSTALL / "plan.json").read_bytes()
        self.pins_before = boot.PINS.read_bytes()
        self.targets, self.rendered, self.preserved = admission.render_unit_layout(
            self.inputs, self.previous, self.bundle, admission.HYPE_PLAN)
        self.next_pins = admission.build_next_pins(self.pins_before, self.previous, self.targets)
        six_dir = admission.packet_directory(admission.six.PREPARED_ROOT, report["bundlePlanSha256"] + "-" + args.six_run)
        self.six_files = admission.packet_files(six_dir, set(gate.RUNNER_SPECS))
        self.marker, self.documents = render_six_authorities(
            self.bundle, report["bundlePlanSha256"], self.six_files, gate._now_ms())
        # The boot manifest and the marker must be rendered using the identical
        # issuedAt value, including its exact bytes.
        stamp = json.loads(self.marker)["issuedAt"]
        self.successor = admission.render_successor_boot(
            self.previous, self.targets, self.rendered, self.preserved, self.bundle, report["bundlePlanSha256"],
            self.six_files, report["v4EvidenceHashes"], report["hypePermitHash"], stamp)
        self.hype_permit = immutable_bytes(admission.packet_directory(
            admission.PRIVATE_CAPACITY_PERMITS, HYPE + "-" + args.hype_run) / "hype-permit.json", 0o400)
        self.marker_path = gate.PERMIT_ROOT / "bundles" / (report["bundlePlanSha256"] + ".active.json")
        self.hype_path = admission.HYPE_AUTHORITY / (HYPE + ".order-enable.json")
        self.v4_packet = admission.packet_directory(admission.V4_PROOFS, V4 + "-" + args.v4_proof)
        self.units = RunnerCohort(self.previous, json.loads(self.successor))
        ROOT.mkdir(mode=0o700, exist_ok=True)
        gate.trusted_dir(ROOT, 0o700)
        self.directory = ROOT / args.run
        self.directory.mkdir(mode=0o700)
        self.installed, self.masks = [], {}
        self.previous_v4 = self.inputs["releases"]["v4"]["previous"]
        self.old_refresh = "disdex-v4-dynamic-evidence-refresh@" + self.previous_v4
        self.new_refresh = "disdex-v4-dynamic-evidence-refresh@" + V4
        self.timer_enabled = False
        self.paths, self.snapshot_digest = [], None
        self.cycles = {}
        self.deployment_exclusive = True

    def safe(self):
        boot.verify_shared(self.previous)
        capacity.verify_reservation_off()
        gate.require(gate._read_hold_for_source(V4)[2] == self.report["globalHoldSha256"],
                     "CAPACITY_ROOT_HOLD_CHANGED")
        return gate._safe_flat_get(gate.RELEASE_ROOT / self.previous_v4)

    def no_authority(self):
        return not any(path.exists() or path.is_symlink() for path in (self.marker_path, self.hype_path))

    def capture(self):
        self.timer_enabled = gate._service_property(self.old_refresh + ".timer", "UnitFileState") == "enabled"
        gate.systemctl("disable", "--now", self.old_refresh + ".timer")
        gate.systemctl("stop", self.old_refresh + ".service")
        paths = {boot.PINS, *v4_public_paths(V4).values()}
        for root in STATE_ROOTS:
            if root.exists():
                gate.require(root.resolve() == root, "CAPACITY_STATE_ROOT_UNTRUSTED")
                paths.update(root.rglob("*.json"))
        paths.add(Path("/var/lib/disdex/hype-h48/live") / HYPE / "journal.json")
        paths.update(SYSTEMD / row["unit"] for row in self.previous["runners"])
        gate.require(len(paths) <= 512, "CAPACITY_STATE_INVENTORY_TOO_LARGE")
        self.paths = sorted(paths)
        self.snapshot_digest = capture_known_files(self.directory / "snapshot", self.paths, 1000)
        for row in self.previous["runners"]:
            path = SYSTEMD / row["unit"]
            self.masks[path] = path.read_bytes() if path.is_file() else None
            if path.is_file():
                path.unlink()
            gate.require(not path.exists() and not path.is_symlink(), "CAPACITY_PREDECESSOR_MASK_CONFLICT")
            path.symlink_to("/dev/null")
        sync_directory(SYSTEMD)
        gate.systemctl("daemon-reload")
        for row in self.previous["runners"]:
            gate.require(boot.run_state(row["unit"])["LoadState"] == "masked", "CAPACITY_PREDECESSOR_NOT_MASKED")
        emit("PREDECESSORS_QUIESCED", snapshotSha256=self.snapshot_digest)

    def install(self, path, raw):
        gate.install_exact(path, raw)
        self.installed.append((path, raw))

    def prepare(self):
        self.safe()
        prepare_runtime_namespace_directories(self.inputs, create=True)
        cache = Path(capacity.CACHE_DIR)
        if not cache.exists():
            cache.mkdir(mode=0o750)
            os.chown(cache, 1000, 1000)
        gate.require(cache.resolve() == cache and cache.is_dir() and cache.stat().st_uid == 1000
                     and not cache.stat().st_mode & 0o002, "CAPACITY_CONFIRMED_CACHE_DIRECTORY_UNSAFE")
        for group in self.inputs["releases"].values():
            release = gate.RELEASE_ROOT / group["sha"]
            gate.normalize_release_directory_permissions(release)
            gate.normalize_release_marker_permissions(release / ".disdex-release-sha")
        gate._normalize_bundle_v52_bridge_metadata(gate.RELEASE_ROOT / gate.CAPACITY_V52_SOURCE_SHA)
        publish_v4_documents(self.v4_packet, self.report["v4EvidenceHashes"])
        for scope, files in self.documents.items():
            for path, raw in files.items():
                if path != gate.permit_path(scope, self.targets[scope][0]):
                    self.install(path, raw)
        for path, raw in self.rendered.items():
            self.install(path, raw)
        self.install(Path(capacity.HISTORY_PHASE_PATH), capacity.HISTORY_PHASE_CONTENT.encode("ascii"))
        verify_preserved_unit_artifacts(self.preserved)
        gate.prepare_h48_runtime_evidence(HYPE)
        for scope, name in (("V12_V4", "V4"), ("PENGU_V8", "PENGU"), ("QUALITY102_CAUSAL_V1", "Q102"),
                            ("V52", "V52"), ("FET_BRK48_RESIDUAL", "FET"), ("IDLE_PRIORITY_SHORT", "IDLE"),
                            ("HYPE_TREND_LONG", "HYPE")):
            goal = admission.HYPE_GOAL if name == "HYPE" else admission.BUNDLE_GOAL
            bind_live_dd_source(self.targets[scope][0], name, goal)
            gate._validate_live_dd_observer(self.targets[scope][0], name)
        migrate_shared_lineage(self.previous, self.targets, self.directory, self.safe)
        migrate_hype_journal()
        idle = next(row for row in self.bundle["runners"] if row["runner"] == "IDLE_PRIORITY_SHORT")
        gate._issue_idle_r26_operational(
            {**idle, "holdRaw": gate._read_hold_for_source(V4)[1],
             "killSwitchSha256": self.report["globalHoldSha256"]},
            next(row for row in owner_rows() if row["id"] == admission.BUNDLE_GOAL), self.args.run)
        restore_one(boot.PINS, self.next_pins, {"uid": 0, "gid": 0, "mode": 0o444})
        verify_namespace_sources(self.targets, self.rendered, self.preserved)
        gate.systemctl("daemon-reload")
        emit("SUCCESSOR_CONFIGURATION_INSTALLED", ordersEnabled=False)

    def verify_cycles(self):
        # Capture immediately after all new services start. Refresh preparation
        # must not discard a genuine new hourly decision completed meanwhile.
        self.capture_started_units()
        # V4 must first publish its own fresh process-bound evidence. The old
        # refresh has been stopped before any new evidence was installed.
        service, timer = refresh.refresh_units_for_release(gate.RELEASE_ROOT / V4)
        for suffix, raw in ((".service", service), (".timer", timer)):
            self.install(SYSTEMD / (self.new_refresh + suffix), raw)
        gate.systemctl("daemon-reload")
        start_signed_refresh(self.new_refresh + ".service")
        gate.systemctl("enable", "--now", self.new_refresh + ".timer")
        for scope, files in self.documents.items():
            permit_path = gate.permit_path(scope, self.targets[scope][0])
            self.install(permit_path, files[permit_path])
        # The approved pending maintenance takes LOCK_SH. Keep other Root
        # mutations excluded while allowing its signed GET-only safety work.
        self.deployment_exclusive = False
        acquire_deployment_lock(self.deployment_fd, shared=True)
        try:
            self.observe_cycles()
        finally:
            acquire_deployment_lock(self.deployment_fd)
            self.deployment_exclusive = True

    def capture_started_units(self):
        self.initial = {row["scope"]: boot.run_state(row["unit"])
                        for row in json.loads(self.successor)["runners"]}
        self.start_floors = {scope: boot.process_start_floor(state, gate._now_ms())
                             for scope, state in self.initial.items()}

    def observe_cycles(self):
        observed = {}
        self.verified_ticks = {}
        deadline = time.monotonic() + 3900
        while time.monotonic() < deadline:
            boot.verify_shared(self.previous)
            gate.require(self.no_authority(), "CAPACITY_WARMUP_AUTHORITY_VISIBLE")
            self.units.successor_is_active()
            for row in json.loads(self.successor)["runners"]:
                scope = row["scope"]
                state = boot.run_state(row["unit"])
                gate.require((state["MainPID"], state["NRestarts"]) ==
                             (self.initial[scope]["MainPID"], self.initial[scope]["NRestarts"]),
                             "CAPACITY_SUCCESSOR_RESTARTED:" + scope)
                at = boot.tick_at(row, int(state["MainPID"]), self.start_floors[scope], capture=self.verified_ticks)
                if at and at > observed.get(scope, [0])[-1]:
                    observed.setdefault(scope, []).append(at)
            if all(len(observed.get(scope, [])) >= count for scope, count in boot.MINIMUM_TICKS.items()):
                break
            time.sleep(3)
        gate.require(all(len(observed.get(scope, [])) >= count for scope, count in boot.MINIMUM_TICKS.items()),
                     "CAPACITY_SUCCESSOR_CYCLES_NOT_OBSERVED")
        self.cycles = observed
        self.safe()
        emit("SEVEN_RUNNER_WARMUP_VERIFIED", cycles={scope: len(v) for scope, v in observed.items()})

    def confirm_commit_tick(self, row, runtime, started, lock_floor):
        scope = row["scope"]
        initial = self.initial[scope]
        gate.require((runtime["MainPID"], runtime["NRestarts"]) == (initial["MainPID"], initial["NRestarts"]),
                     "CAPACITY_SUCCESSOR_RESTARTED:" + scope)
        pid = int(runtime["MainPID"])
        current = boot.read_obj(boot.TICKS / (boot.TAGS[scope] + ".json"))
        completed = boot.verified_completed_tick(row, pid, started, current)
        if completed is not None:
            return completed
        # During this transaction's held account lease, these exact peers can
        # replace a completed tick with a no-order lock wait. Never count that
        # wait as a cycle. Revalidate the actual observed warmup record instead.
        if (scope not in COMMIT_LOCK_REASONS or current.get("status") != "locked"
                or current.get("reason") != COMMIT_LOCK_REASONS[scope]
                or current.get("newOrdersAllowed") is not False):
            return None
        waiting = boot.tick_identity_at(row, pid, max(started, lock_floor), current)
        previous = self.verified_ticks.get(scope)
        if waiting is None or previous is None:
            return None
        completed = boot.verified_completed_tick(row, pid, started, previous)
        return completed if completed is not None and completed < waiting else None

    def restore(self):
        # This is called only after signed flat reconciliation under the held
        # account lease and after all successor services have stopped.
        gate.require(self.no_authority(), "CAPACITY_ROLLBACK_ENTRY_AUTHORITY_PRESENT")
        gate.require(self.deployment_exclusive, "CAPACITY_ROLLBACK_DEPLOYMENT_LOCK_REQUIRED")
        if (SYSTEMD / (self.new_refresh + ".timer")).exists():
            gate.systemctl("disable", "--now", self.new_refresh + ".timer")
        if gate._service_property(self.new_refresh + ".service", "LoadState") != "not-found":
            gate.systemctl("stop", self.new_refresh + ".service")
        stop_unused_successor_broker()
        for path, raw in reversed(self.installed):
            gate.require(immutable_bytes(path) == raw, "CAPACITY_ROLLBACK_CONFIG_CHANGED")
            path.unlink()
            sync_directory(path.parent)
        for path in self.masks:
            gate.require(path.is_symlink() and os.readlink(path) == "/dev/null", "CAPACITY_ROLLBACK_MASK_CHANGED")
            path.unlink()
        if self.snapshot_digest:
            restore_known_files(self.directory / "snapshot", self.paths, self.snapshot_digest,
                                fingerprints(self.paths, 1000), 1000)
        gate.systemctl("daemon-reload")
        gate.systemctl("restart", capacity.HISTORY_TIMER_UNIT)
        if self.timer_enabled:
            gate.systemctl("enable", "--now", self.old_refresh + ".timer")
        emit("PREDECESSOR_CONFIGURATION_RESTORED", ordersSent=0, cancelsSent=0, positionChangesSent=0)

    def publish(self, lease, authorize):
        gate.require(self.deployment_exclusive, "CAPACITY_PUBLISH_DEPLOYMENT_LOCK_REQUIRED")
        self.units.successor_is_active()
        lease.assert_held()
        lock_floor = lease.acquired_at_ms
        def confirm_tick(row, runtime, started):
            lease.assert_held()
            return self.confirm_commit_tick(row, runtime, started, lock_floor)
        emit("READY_FOR_FRESH_JOINT_SIGNATURES")
        final_tokens = input_tokens()
        result = publish_joint_authority(
            lease, self.report["bundlePlanSha256"], HYPE, self.marker, self.hype_permit,
            self.boot_before, self.successor, authorize=lambda: authorize(final_tokens, consume=True),
            recheck_safety=self.safe, confirm_tick=confirm_tick)
        if result["status"] == "CAPACITY_JOINT_AUTHORITY_COMMITTED":
            gate.systemctl("restart", capacity.HISTORY_TIMER_UNIT)
        return {**result, "processingEvidence": self.cycles, "targetUnits": self.targets}


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--mode", choices=("preflight", "execute", "recover-dependency"), required=True)
    for name in ("candidate", "ci", "run", "six-run", "v4-proof", "hype-run", "inputs", "bundle", "plan"):
        parser.add_argument("--" + name, required=True)
    args = parser.parse_args()
    gate.require(os.geteuid() == 0 and gate.SHA_RE.fullmatch(args.candidate)
                 and all(gate.RUN_ID_RE.fullmatch(v) for v in (args.ci, args.run, args.six_run, args.hype_run))
                 and (args.mode == 'recover-dependency' and args.v4_proof == ''
                      or args.mode != 'recover-dependency' and admission.re.fullmatch("[a-f0-9]{32}", args.v4_proof)),
                 "CAPACITY_ROOT_INVOCATION_INVALID")
    root = Path(__file__).parent
    plan_raw = immutable_bytes(root / args.plan, 0o444)
    initial_tokens = input_tokens()
    authenticate(plan_raw, args, initial_tokens)
    boot.trusted(gate.EXECUTION_LOCK)
    with os.fdopen(os.open(gate.EXECUTION_LOCK, os.O_RDONLY | os.O_NOFOLLOW), "rb") as lock:
        acquire_deployment_lock(lock.fileno())
        inputs_raw, bundle_raw = (immutable_bytes(root / name, 0o444) for name in (args.inputs, args.bundle))
        if args.mode == 'recover-dependency':
            recover_dependency(args, inputs_raw, bundle_raw, plan_raw, initial_tokens)
            return
        report = admission.admit(inputs_raw, bundle_raw, args.six_run, args.v4_proof, args.hype_run)
        emit("JOINT_ROOT_PREFLIGHT_PASS", **report)
        if args.mode == "preflight":
            return
        authenticate(plan_raw, args, initial_tokens, consume=True)
        transition = Transition(args, report, inputs_raw, bundle_raw)
        transition.deployment_fd = lock.fileno()
        result = switch_runner_cohort(
            transition.units, lambda: account_lease(transition.previous_v4, args.run),
            signed_flat=transition.safe, capture=transition.capture, prepare=transition.prepare,
            verify_cycles=transition.verify_cycles,
            publish=lambda lease: transition.publish(lease, lambda tokens, consume: authenticate(
                plan_raw, args, tokens, consume=consume)),
            restore=transition.restore, rollback_allowed=transition.no_authority)
        emit("JOINT_ROOT_EXECUTION_RESULT", **result)


if __name__ == "__main__":
    def interrupted(*_):
        raise RuntimeError("CAPACITY_ROOT_INTERRUPTED")
    for sig in (signal.SIGTERM, signal.SIGINT, signal.SIGHUP):
        signal.signal(sig, interrupted)
    try:
        main()
    except BaseException as error:
        emit("JOINT_ROOT_STOPPED", reason=safe_error_code(error))
        sys.exit(1)
