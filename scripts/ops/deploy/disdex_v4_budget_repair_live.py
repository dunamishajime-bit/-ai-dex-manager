"""Replace the stopped V4 capacity instance under the existing bundle purpose."""
import json
import os
from pathlib import Path
import re
import select
import signal
import subprocess
import sys
import time

import disdex_aster_capacity_activation_admission as admission
import disdex_runner_scoped_order_enable as gate
import disdex_stable4_pinned_boot_restore as boot
import disdex_v4_scoped_refresh_schedule as refresh
from disdex_aster_capacity_boot_plan import candidate_authority_source, expected_authorities
from disdex_aster_capacity_config_packet import immutable_bytes, sync_directory
from disdex_aster_capacity_cutover_preflight import rotate_boot_plan
from disdex_aster_capacity_joint_approval import BUNDLE_GOAL, CHARTERS, HYPE_GOAL, NONCES, PUBLIC_KEY
from disdex_aster_capacity_native_transition import V4 as OLD, V4_BUDGET_REPAIR as SOURCE, publish_v4_documents, v4_public_paths
from disdex_aster_capacity_recovery_files import capture_known_files, fingerprints, read_known_file, restore_known_files, restore_one
from disdex_aster_capacity_unit_plan import FINAL, SYSTEMD, V4_CACHE, read_broker_template, rebase_unit_file, render_v4_cache
from disdex_h48_stop8_preactivation import V4_FILES as HYPE_PEER_FILES
from disdex_h48_stop8_permit_renewal import RenewalUnsettled, renewal_lease
from disdex_owner_approval import acquire_deployment_lock, verify
from disdex_stable4_dd30_monitor_cutover import CURRENT_PLAN, adopted_gross_env, verify_running_gross_env
from disdex_v4_companion_dd import read_trusted


SCOPE = "V12_V4"
CONTROL = "a4595243a82bfc587aacc33ac650aa8247083c16"
ISSUANCE = "593d593841cb328dea682185bd255529bce0bfd53b2fc8992b7a093c207c5a96"
BUNDLE = "fd3268d23283605bfd799e84c0c16539bd02344d68fcb99a82e31d7f52db2be4"
CHILD_PLAN = "99fc1a8bb408882c7683e110429e16e71cc7d74856d3532df43f9a2ad35dcc03"
HOLD = "928a1c83b08c6445211639631ed69ccf7ea935741cb21786c41fc63e294322cf"
PROXY = "b5cbda5c0be8ef035e25405bc87ec914ad40e940434b57ada5b9aac548263a89"
FAILED_REFRESH_UNIT_SHA256 = "3883355867c9e25802804113b622fdb4d37b1c75828407dc486de1b7d1453768"
ORDER_STORE = Path("/home/deploy/disdex-ui/shared/data/deploy-approvals.json")
BOOT_PATH = boot.INSTALL / "plan.json"
STATE = Path("/var/lib/disdex/v12-v4/orders.json")
TRANSACTIONS = boot.OPS / "v4-budget-repair-transactions"
PEER_LOCK_REASONS = {
    "PENGU_V8": "Another PENGU Dual LS tick owns the account lock.",
    "QUALITY102_CAUSAL_V1": "Q102 shared account lock is busy or requires review.",
    "IDLE_PRIORITY_SHORT": "IDLE_PRIORITY_SHORT_ACCOUNT_LOCK_BUSY",
}
COUNTERS = dict.fromkeys(("ordersSent", "cancelsSent", "positionChangesSent"), 0)
WARMUP_IDLE_SECONDS = 390
WARMUP_TOTAL_SECONDS = 900
OLD_UNIT = f"disdex-v12-v4@{OLD}.service"
UNIT = f"disdex-v12-v4@{SOURCE}.service"
BROKER = f"disdex-v4-rate-budget-broker@{SOURCE}.service"
OLD_BROKER = f"disdex-v4-rate-budget-broker@{OLD}.service"
OLD_REFRESH = f"disdex-v4-dynamic-evidence-refresh@{OLD}"
REFRESH = f"disdex-v4-dynamic-evidence-refresh@{SOURCE}"
RELEASE = gate.RELEASE_ROOT / SOURCE
MARKER = gate.PERMIT_ROOT / "bundles" / (BUNDLE + ".active.json")


def emit(status, **body):
    print(json.dumps({"status": status, **body}, sort_keys=True), flush=True)


def split_boot(plan):
    rows = {row["scope"]: row for row in plan["runners"]}
    gate.require(len(rows) == len(plan["runners"]) == 7 and rows.keys() == boot.TAGS.keys(),
                 "V4_REPAIR_BOOT_RUNNER_SET_INVALID")
    old = rows.pop(SCOPE)
    gate.require(old["sha"] == OLD and old["unit"] == OLD_UNIT, "V4_REPAIR_OLD_PIN_CHANGED")
    return old, {**plan, "runners": list(rows.values())}


def validate_bundle(raw, old_marker):
    bundle = json.loads(raw)
    gate.require(gate.sha256(raw) == BUNDLE and bundle.get("sourceSha") == SOURCE
                 and bundle.get("schema") == "STABLE4_RUNNER_BUNDLE_MANIFEST_V1"
                 and bundle.get("scope") == gate.BUNDLE_SCOPE
                 and bundle.get("operation") == gate.BUNDLE_OPERATION
                 and bundle.get("preparationOnly") is True and bundle.get("ordersEnabled") is True
                 and bundle.get("globalHoldSha256") == HOLD, "V4_REPAIR_BUNDLE_INVALID")
    rows = bundle["runners"]
    names = {row["runner"] for row in rows}
    gate.require(len(rows) == 6 and len(names) == 6 and names == {row["runner"] for row in old_marker["runners"]},
                 "V4_REPAIR_BUNDLE_MEMBER_SET_CHANGED")
    previous = {row["runner"]: row for row in old_marker["runners"]}
    for row in rows:
        name = row["runner"]
        old = previous[name]
        gate.require(row["previousSourceSha"] == old["sourceSha"] and row["scope"] == name
                     and row["operation"] == gate.RUNNER_SPECS[name]["operation"],
                     "V4_REPAIR_BUNDLE_MEMBER_SCOPE_CHANGED")
        if name == SCOPE:
            gate.require(row["sourceSha"] == SOURCE and row["planSha256"] == CHILD_PLAN,
                         "V4_REPAIR_CHILD_PLAN_CHANGED")
        else:
            gate.require(row["sourceSha"] == old["sourceSha"] and row["planSha256"] == old["planSha256"],
                         "V4_REPAIR_PEER_AUTHORITY_CHANGED")
    return bundle


def validate_plan(raw):
    plan = json.loads(raw)
    gate.require(plan.get("schema") == "disdex-v4-budget-repair-cutover/v1"
                 and plan.get("sourceSha") == SOURCE and plan.get("previousSourceSha") == OLD
                 and plan.get("scope") == SCOPE and plan.get("ordersEnabled") is True
                 and plan.get("bundlePlanSha256") == BUNDLE and plan.get("killSwitchSha256") == HOLD,
                 "V4_REPAIR_PLAN_INVALID")
    for key in ("bootSha256", "pinsSha256", "currentPlanSha256"):
        gate.require(gate.SHA256_RE.fullmatch(plan[key]), "V4_REPAIR_PLAN_HASH_INVALID")
    executor = Path(__file__).resolve().parent
    for name, digest in plan["executorsSha256"].items():
        gate.require(re.fullmatch(r"disdex_[a-z0-9_]+\.py", name)
                     and gate.sha256(immutable_bytes(executor / name, 0o400)) == digest,
                     "V4_REPAIR_EXECUTOR_HASH_MISMATCH")
    return plan


def authorize(token, candidate, run, ci, campaign, plan, *, consume=False, orders_enabled=True, goal_id=BUNDLE_GOAL):
    gate.require(goal_id in (BUNDLE_GOAL, HYPE_GOAL), "V4_REPAIR_OWNER_GOAL_INVALID")
    charter = CHARTERS[goal_id]
    now = gate._now_ms()
    rows = json.loads(read_trusted(ORDER_STORE, 8_000_000, owners=(0, 1000)))
    records = [row for row in rows if row.get("id") == goal_id]
    gate.require(len(records) == 1, "V4_REPAIR_OWNER_GOAL_NOT_UNIQUE")
    row = records[0]
    claim = row.get("goalActiveClaim") or {}
    when = claim.get("claimedAt")
    gate.require(row.get("goal") == charter and row.get("status") == "DISPATCHED"
                 and row.get("requestActor") == gate.OWNER and row.get("ordersEnabled") is True
                 and claim.get("candidateSha") == candidate and str(claim.get("runId")) == run
                 and str(claim.get("ciRunId")) == ci and claim.get("planSha256") == campaign
                 and claim.get("ordersEnabled") is orders_enabled and type(when) is int and 0 <= now - when <= 300_000,
                 "V4_REPAIR_OWNER_CLAIM_INVALID")
    gate.root_immutable(PUBLIC_KEY)
    signed = verify(token, PUBLIC_KEY, gate.REPO, candidate, charter["scope"], gate.OWNER, plan,
                    now=now // 1000, orders_enabled=orders_enabled, nonce_dir=NONCES if consume else None)
    gate.require(signed["issuedAt"] >= when // 1000, "V4_REPAIR_OWNER_SIGNATURE_STALE")
    return signed


def stable_identity(state):
    return tuple(state[k] for k in ("ActiveState", "SubState", "MainPID", "NRestarts", "WorkingDirectory"))


def active(state):
    return state["ActiveState"] == "active" and state["SubState"] == "running" and int(state["MainPID"]) > 0


def quiescent(unit):
    state = boot.run_state(unit)
    return state["ActiveState"] in ("inactive", "failed") and state["MainPID"] == "0"


def read_configs(old, locations):
    config = {}
    for path_text, checksum in old["artifacts"]:
        path = Path(path_text)
        if not path.is_relative_to(SYSTEMD) or path.name in (FINAL, V4_CACHE):
            continue
        metadata, raw = read_known_file(path, 0)
        gate.require(metadata["sha256"] == checksum and metadata["gid"] == 0,
                     "V4_REPAIR_SYSTEMD_INPUT_CHANGED")
        target, content = rebase_unit_file(path, raw, OLD_UNIT, UNIT)
        config[target] = content
    config[SYSTEMD / BROKER] = read_broker_template(RELEASE / "ops/systemd/disdex-v4-rate-budget-broker@.service")
    config[locations["dropin_dir"] / V4_CACHE] = render_v4_cache(SOURCE)
    config[locations["dropin_dir"] / FINAL] = gate.build_dropin(
        unit=UNIT, runner=SCOPE, source_sha=SOURCE, overlay_source=locations["overlay_source"],
        base_target=locations["common"], env_file=locations["env"], gross_environment=adopted_gross_env(SCOPE),
        confirmed_bars_cache=True, staging=True)
    return config


class Repair:
    def __init__(self, raw, bundle_raw):
        self.plan = validate_plan(raw)
        self.boot_raw = immutable_bytes(BOOT_PATH, 0o444)
        self.boot = boot.load_plan(BOOT_PATH)
        self.old, self.peers = split_boot(self.boot)
        gate.require(gate.sha256(self.boot_raw) == self.plan["bootSha256"] and self.boot["holdSha256"] == HOLD
                     and self.boot_raw == immutable_bytes(BOOT_PATH, 0o444), "V4_REPAIR_BOOT_BASE_CHANGED")
        self.pin_meta, pins = read_known_file(boot.PINS, 0)
        self.current_meta, current = read_known_file(CURRENT_PLAN, 0)
        gate.require(gate.sha256(pins) == self.plan["pinsSha256"]
                     and gate.sha256(current) == self.plan["currentPlanSha256"], "V4_REPAIR_POINTER_CHANGED")
        self.pins, self.current = json.loads(pins), json.loads(current)
        gate.require(self.current.get("schema") == "disdex-unified-deployment-plan/v2"
                     and self.current.get("ordersEnabled") is False
                     and self.current["runners"] == {k: v["sha"] for k, v in self.pins["runners"].items()},
                     "V4_REPAIR_CURRENT_PLAN_PIN_MISMATCH")
        self.states = boot.verify_units(self.boot)
        prior = self.states[SCOPE]
        gate.require(prior["ActiveState"] == "failed" and prior["MainPID"] == "0" and quiescent(UNIT)
                     and gate._service_property(OLD_UNIT, "Result") == "exit-code"
                     and gate._service_property(OLD_UNIT, "ExecMainStatus") == "2"
                     and not boot.sysctl("list-units", "--plain", "--no-legend", "--state=active,activating",
                                         "disdex-v12-v4-monitor@*.service"), "V4_REPAIR_UNIT_STATE_UNSAFE")
        self.hold, _, hold_hash = gate._read_hold_for_source(SOURCE)
        gate.require(hold_hash == HOLD, "V4_REPAIR_HOLD_CHANGED")
        old_permit = gate.permit_path(SCOPE, OLD)
        self.predecessor = json.loads(immutable_bytes(old_permit, 0o444))
        old_marker = gate.PERMIT_ROOT / "bundles" / (self.predecessor["bundleActivationPlanSha256"] + ".active.json")
        self.authority = json.loads(immutable_bytes(old_marker, 0o444))
        gate.require(self.authority["approvalId"] == self.predecessor["approvalId"] == BUNDLE_GOAL
                     and self.authority["killSwitchSha256"] == HOLD and self.authority["active"] is True,
                     "V4_REPAIR_EXISTING_GRANT_MISMATCH")
        self.bundle = validate_bundle(bundle_raw, self.authority)
        gate.require(self.bundle["previousBootPlanSha256"] == self.plan["bootSha256"],
                     "V4_REPAIR_BUNDLE_PREDECESSOR_CHANGED")
        member = next(row for row in self.bundle["runners"] if row["runner"] == SCOPE)
        gate.require(gate.sha256(immutable_bytes(old_permit, 0o444)) == member["previousPermitSha256"],
                     "V4_REPAIR_PREVIOUS_GRANT_MISMATCH")
        self.locations = gate._permit_locations(SCOPE, SOURCE)
        self.units = read_configs(self.old, self.locations)
        self.public = v4_public_paths(SOURCE)
        self.write_paths = sorted({boot.PINS, CURRENT_PLAN, STATE, *self.public.values()})
        self.installed = {}
        self.mask = SYSTEMD / OLD_UNIT
        self.drained = False
        self.old_broker_running = active(boot.run_state(OLD_BROKER))
        self.masked = False
        self.committed = False
        self.snapshot = None
        self.confirm_safety(wait_for_dd=True)

    def confirm_safety(self, *, wait_for_dd=False):
        if wait_for_dd:
            # No venue account lease is held on these paths. Wait only for
            # the real signed writer; still recheck all safety gates below.
            gate._wait_for_live_dd_observer(SOURCE, "V4")
        gate.require(immutable_bytes(BOOT_PATH, 0o444) == self.boot_raw, "V4_REPAIR_BOOT_BASE_CHANGED")
        boot.verify_shared(self.boot)
        admission.capacity.verify_reservation_off()
        verify = boot.verify_units(self.peers)
        gate.require(all(active(state) and stable_identity(state) == stable_identity(self.states[name])
                         for name, state in verify.items()), "V4_REPAIR_PEER_RUNTIME_CHANGED")
        gate._validate_live_dd_observer(SOURCE, "V4")
        return verify

    def confirm_release(self):
        gate._validate_candidate_source_for_readiness(SOURCE)
        immutable_bytes(RELEASE / "lib/disdex-v4-rate-budget-proxy.ts", 0o444, release_digest=PROXY)
        immutable_bytes(RELEASE / "deploy/v4-staged-overlay/files/lib/disdex-v4-rate-budget-proxy.ts.src",
                        0o444, release_digest=PROXY)
        # HYPE's unchanged permit and renewal proof bind this peer contract.
        # The budget transport patch must not affect any of those files.
        for relative in HYPE_PEER_FILES:
            metadata, before = read_known_file(gate.RELEASE_ROOT / OLD / relative, 0)
            gate.require(metadata and metadata["mode"] == 0o444 and metadata["gid"] in (0, 1000),
                         "V4_REPAIR_HYPE_PEER_SOURCE_UNTRUSTED")
            immutable_bytes(RELEASE / relative, 0o444, release_digest=gate.sha256(before))
        gate.require(quiescent(BROKER)
                     and boot.sysctl("is-enabled", OLD_REFRESH + ".timer") == "enabled"
                     and boot.sysctl("is-active", OLD_REFRESH + ".timer") == "active",
                     "V4_REPAIR_REFRESH_OR_BROKER_STATE_CHANGED")
        absent = {self.mask, MARKER, self.locations["permit"], self.locations["env"], self.locations["overlay_source"],
                  self.locations["permit_module"], self.public["time37"], self.public["refreshLease"],
                  SYSTEMD / (REFRESH + ".service"), SYSTEMD / (REFRESH + ".timer")}
        self.refresh_units = refresh.refresh_units_for_release(RELEASE)
        residue_path = SYSTEMD / (REFRESH + ".service")
        self.residue = inspected_refresh_residue(residue_path, self.refresh_units[0])
        if self.residue is not None:
            absent.remove(residue_path)
        absent.update(path for path in self.units if path.name != "disdex-v12-v4@.service")
        gate.require(all(not p.exists() and not p.is_symlink() for p in absent), "V4_REPAIR_DESTINATION_EXISTS")

    def install(self, path, raw):
        if not path.parent.exists():
            gate.trusted_dir(path.parent.parent)
            path.parent.mkdir(mode=0o755)
        gate.trusted_dir(path.parent)
        gate.require(path.parent.resolve() == path.parent, "V4_REPAIR_DESTINATION_UNTRUSTED")
        gate.install_exact(path, raw)
        self.installed[path] = raw

    def signed_flat(self):
        return gate._safe_flat_get(gate.RELEASE_ROOT / OLD)

    def capture(self, directory, lease):
        self.confirm_safety()
        self.confirm_release()
        self.signed_flat()
        lease.assert_held()
        gate.require(quiescent(OLD_UNIT) and quiescent(UNIT), "V4_REPAIR_PREDECESSOR_STILL_ACTIVE")
        self.drained = True
        gate.systemctl("disable", "--now", OLD_REFRESH + ".timer")
        gate.systemctl("stop", OLD_REFRESH + ".service")
        gate.systemctl("stop", OLD_BROKER)
        metadata, state = read_known_file(STATE, 1000)
        lineage = json.loads(state)
        gate.require(metadata and lineage["releaseSha"] == OLD and lineage["schema"] == 2
                     and not lineage["state"].get("executionReview"), "V4_REPAIR_STATE_NOT_FLAT")
        snapshot = directory / "before"
        self.snapshot_digest = capture_known_files(snapshot, self.write_paths, 1000)
        self.snapshot = snapshot
        if self.residue is not None:
            residue_path = SYSTEMD / (REFRESH + ".service")
            gate.install_exact(directory / "previous-unpublished-refresh.service", self.residue, mode=0o400)
            gate.require(inspected_refresh_residue(residue_path, self.refresh_units[0]) == self.residue,
                         "V4_REPAIR_REFRESH_RESIDUE_CHANGED")
            lease.assert_held()
            residue_path.unlink()
            sync_directory(residue_path.parent)
        self.mask.symlink_to("/dev/null")
        self.masked = True
        sync_directory(SYSTEMD)
        gate.systemctl("daemon-reload")
        refresh.assert_root_mask(OLD_UNIT)

    def prepare(self, proof, v4_hashes, signed):
        gate.normalize_release_directory_permissions(RELEASE)
        gate.normalize_release_marker_permissions(RELEASE / ".disdex-release-sha")
        gate.normalize_common_module_permissions(RELEASE / gate.COMMON_MODULE)
        candidate_authority_source(SOURCE, gate.COMMON_MODULE)
        self.confirm_safety(wait_for_dd=True)
        now = gate._now_ms()
        expiry = min(self.predecessor["expiresAt"], self.authority["expiresAt"], now + 30 * 86_400_000)
        gate.require(expiry - now > 600_000, "V4_REPAIR_PRIOR_GRANT_TOO_CLOSE_TO_EXPIRY")
        self.permit = gate.build_runner_permit(
            approval_record={"id": BUNDLE_GOAL, "ordersEnabled": True}, runner=SCOPE, source_sha=SOURCE,
            plan_sha256=CHILD_PLAN, scope=SCOPE, operation=gate.RUNNER_SPECS[SCOPE]["operation"],
            kill_switch=self.hold, kill_switch_sha256=HOLD, nonce_sha256=gate.sha256(signed["nonce"].encode("ascii")),
            issued_at=now, expires_at=expiry)
        self.permit.update(schema=gate.BUNDLE_PERMIT_SCHEMA, bundleActivationPlanSha256=BUNDLE)
        publish_v4_documents(proof, v4_hashes, source=SOURCE)
        migrate_lineage(self.signed_flat)
        self.install(self.locations["permit_module"],
                     candidate_authority_source(SOURCE, "lib/runner-order-permit.ts"))
        self.install(self.locations["overlay_source"],
                     gate.build_common_kill_switch_overlay(gate._validate_candidate_source(SOURCE), runner=SCOPE,
                                                           permit_module_path=str(self.locations["permit_module"])))
        self.install(self.locations["env"], gate.build_env(runner=SCOPE, source_sha=SOURCE, plan_sha256=CHILD_PLAN,
                                                           approval_id=BUNDLE_GOAL, permit=self.locations["permit"]))
        for path, raw in self.units.items():
            if path.name == "disdex-v12-v4@.service":
                gate.require(path.read_bytes() == raw, "V4_REPAIR_UNIT_TEMPLATE_CHANGED")
            else:
                self.install(path, raw)
        for suffix, raw in zip((".service", ".timer"), self.refresh_units, strict=True):
            self.install(SYSTEMD / (REFRESH + suffix), raw)
        self.pins["runners"][SCOPE].update(sha=SOURCE, serviceUnit=UNIT, releaseRoot=RELEASE.as_posix())
        self.current["runners"][SCOPE] = SOURCE
        restore_one(boot.PINS, gate.canonical(self.pins), self.pin_meta)
        restore_one(CURRENT_PLAN, gate.canonical(self.current), self.current_meta)
        gate.systemctl("daemon-reload")
        refresh.assert_root_mask(OLD_UNIT)
        gate.systemctl("start", UNIT)
        self.runtime = boot.run_state(UNIT)
        gate.require(active(self.runtime) and self.runtime["WorkingDirectory"] == str(RELEASE),
                     "V4_REPAIR_TARGET_NOT_RUNNING")
        verify_running_gross_env(UNIT, SCOPE)
        pid = int(self.runtime["MainPID"])
        gate.require(gate._namespace_hash(pid, self.locations["common"]) ==
                     gate.sha256(self.installed[self.locations["overlay_source"]])
                     and gate._namespace_hash(pid, RELEASE / "lib/disdex-v4-rate-budget-proxy.ts") == PROXY,
                     "V4_REPAIR_RUNTIME_TRANSPORT_MISMATCH")
        gate.wait_for_aster_rate_budget_quiet()
        before = self.public["refreshCommit"].read_bytes()
        gate.systemctl("start", REFRESH + ".service")
        after = self.public["refreshCommit"].read_bytes()
        commit = json.loads(after)
        gate.require(after != before and commit.get("sha") == SOURCE and commit.get("planSha256") == ISSUANCE
                     and commit.get("ordersEnabled") is False and commit.get("authorizesTrading") is False,
                     "V4_REPAIR_SIGNED_REFRESH_NOT_CURRENT")
        gate.systemctl("enable", "--now", REFRESH + ".timer")
        self.install(self.locations["permit"], gate.canonical(self.permit))

    def warm(self, lock_fd):
        begin = boot.process_start_floor(self.runtime, gate._now_ms())
        pid = int(self.runtime["MainPID"])
        self.cycles = []
        row = {"scope": SCOPE, "sha": SOURCE, "unit": UNIT}
        self.peer_ticks = {}
        started = time.monotonic()
        progress_deadline = started + WARMUP_IDLE_SECONDS
        total_deadline = started + WARMUP_TOTAL_SECONDS
        acquire_deployment_lock(lock_fd, shared=True)
        try:
            while time.monotonic() < min(progress_deadline, total_deadline):
                peer_states = self.confirm_safety(wait_for_dd=True)
                gate.require(not MARKER.exists() and not MARKER.is_symlink() and quiescent(OLD_UNIT)
                             and stable_identity(boot.run_state(UNIT)) == stable_identity(self.runtime),
                             "V4_REPAIR_TARGET_CHANGED")
                # Preserve the last verified proof if a peer's next cycle
                # reports lock contention. Final validation still checks PID,
                # SHA, freshness and that the lock wait is within our lease.
                for peer in self.peers["runners"]:
                    if peer["scope"] in PEER_LOCK_REASONS:
                        current = peer_states[peer["scope"]]
                        boot.tick_at(peer, int(current["MainPID"]), boot.process_start_floor(current, gate._now_ms()),
                                     capture=self.peer_ticks)
                observed = boot.tick_at(row, pid, begin)
                if observed and observed > (self.cycles[-1] if self.cycles else 0):
                    self.cycles.append(observed)
                    progress_deadline = time.monotonic() + WARMUP_IDLE_SECONDS
                if len(self.cycles) >= 3:
                    return
                time.sleep(3)
        finally:
            acquire_deployment_lock(lock_fd)
        raise ValueError("V4_REPAIR_THREE_TICKS_NOT_PROVED")

    def publish(self, lease, signature):
        self.confirm_safety()
        self.signed_flat()
        lease.assert_held()
        gate.require(quiescent(OLD_UNIT) and stable_identity(boot.run_state(UNIT)) == stable_identity(self.runtime),
                     "V4_REPAIR_TARGET_CHANGED")
        gate._validate_v4_live_evidence(RELEASE, SOURCE)
        gate.require(boot.sysctl("is-active", REFRESH + ".timer") == "active", "V4_REPAIR_REFRESH_TIMER_NOT_ACTIVE")
        signature()
        members = [{key: row[key] for key in ("runner", "sourceSha", "planSha256")} for row in self.bundle["runners"]]
        marker_raw = gate.canonical({**self.authority, "runners": members, "executionPlanSha256": BUNDLE,
                                     "issuedAt": gate._now_ms(), "expiresAt": self.permit["expiresAt"]})
        authority_paths = expected_authorities(SCOPE, SOURCE, BUNDLE)
        hashes = {path: gate.sha256(path.read_bytes()) for path in authority_paths - {MARKER}}
        hashes[MARKER] = gate.sha256(marker_raw)
        hashes.update({path: gate.sha256(raw) for path, raw in self.units.items() if path.name != BROKER})
        successor = {**self.boot, "runners": [
            ({"scope": SCOPE, "sha": SOURCE, "unit": UNIT, "pin": [SOURCE, UNIT],
              "artifacts": [[p.as_posix(), d] for p, d in sorted(hashes.items())]}
             if row["scope"] == SCOPE else row) for row in self.boot["runners"]]}
        # Holding the account lease prevents V4 entries while verifying the
        # link and the complete durable boot contract.
        def tick(row, state, floor):
            observed = boot.tick_at(row, int(state["MainPID"]), floor)
            if observed is not None:
                return observed
            if row["scope"] == SCOPE:
                return None
            scope = row["scope"]
            if scope not in PEER_LOCK_REASONS:
                return None
            current = boot.read_obj(boot.TICKS / (boot.TAGS[scope] + ".json"))
            if (current.get("status") != "locked" or current.get("newOrdersAllowed") is not False
                    or current.get("reason") != PEER_LOCK_REASONS[scope]):
                return None
            pid = int(state["MainPID"])
            waiting = boot.tick_identity_at(row, pid, max(floor, lease.acquired_at_ms), current)
            peer = self.peer_ticks.get(scope)
            if waiting is None or peer is None:
                return None
            completed = boot.verified_completed_tick(row, pid, floor, peer)
            return completed if completed is not None and completed < waiting else None

        try:
            gate._publish_bundle_activation(MARKER, marker_raw, plan_sha256=BUNDLE)
            verify_runtime_permit()
            digest = rotate_boot_plan(gate.canonical(successor), expected_previous=gate.sha256(self.boot_raw),
                                      confirm_tick=tick)
        except BaseException:
            try:
                gate.require(immutable_bytes(BOOT_PATH, 0o444) == self.boot_raw,
                             "V4_REPAIR_BOOT_COMMIT_REQUIRES_AUDIT")
                lease.assert_held()
                if MARKER.exists() or MARKER.is_symlink():
                    gate.require(immutable_bytes(MARKER, 0o444) == marker_raw, "V4_REPAIR_MARKER_CHANGED")
                    MARKER.unlink()
                    sync_directory(MARKER.parent)
            except BaseException as error:
                raise RenewalUnsettled("V4_REPAIR_BOOT_COMMIT_REQUIRES_AUDIT") from error
            raise
        self.committed = True
        return digest

    def rollback(self, lease):
        gate.require(not self.committed and not MARKER.exists() and not MARKER.is_symlink()
                     and immutable_bytes(BOOT_PATH, 0o444) == self.boot_raw, "V4_REPAIR_ROLLBACK_REQUIRES_AUDIT")
        self.signed_flat()
        lease.assert_held()
        gate.systemctl("stop", UNIT)
        if SYSTEMD / (REFRESH + ".timer") in self.installed:
            gate.systemctl("disable", "--now", REFRESH + ".timer")
            gate.systemctl("stop", REFRESH + ".service")
        gate.systemctl("stop", BROKER)
        gate.require(quiescent(UNIT) and quiescent(OLD_UNIT), "V4_REPAIR_ROLLBACK_UNITS_NOT_QUIESCENT")
        if self.snapshot is not None:
            restore_known_files(self.snapshot, self.write_paths, self.snapshot_digest,
                                fingerprints(self.write_paths, 1000), 1000)
        for path, content in reversed(tuple(self.installed.items())):
            gate.require(path.read_bytes() == content, "V4_REPAIR_ROLLBACK_FILE_CHANGED")
            path.unlink()
            sync_directory(path.parent)
        if self.masked:
            gate.require(self.mask.is_symlink() and os.readlink(self.mask) == "/dev/null", "V4_REPAIR_MASK_CHANGED")
            self.mask.unlink()
            sync_directory(self.mask.parent)
        gate.systemctl("daemon-reload")
        if self.drained:
            if self.old_broker_running:
                gate.systemctl("start", OLD_BROKER)
            gate.systemctl("enable", "--now", OLD_REFRESH + ".timer")
        self.confirm_safety()
        emit("V4_REPAIR_ROLLED_BACK", sourceSha=OLD, **COUNTERS)


def migrate_lineage(signed_flat):
    """Retry only a proven pre-write contention while V4 is quiescent."""
    original = read_known_file(STATE, 1000)
    for attempt in range(4):
        gate.require(quiescent(OLD_UNIT) and quiescent(UNIT) and read_known_file(STATE, 1000) == original,
                     "V4_REPAIR_LINEAGE_STATE_CHANGED")
        venue = signed_flat()
        try:
            return gate._migrate_v4_execution_lineage_if_needed(source_sha=SOURCE, venue=venue)
        except ValueError as error:
            message = str(error).strip()
            prefix = "V4_EXECUTION_LINEAGE_MIGRATION_FAILED:"
            if not message.startswith(prefix):
                raise
            reason = message.removeprefix(prefix).strip()
            transient = re.fullmatch(r"V4_ACTIVE_REBIND_ACCOUNT_LOCK_BUSY|ASTER_GLOBAL_RATE_BUDGET_LOCK_TIMEOUT|"
                                     r"ASTER_GLOBAL_RATE_BUDGET_SATURATED:[0-9]{1,9}", reason)
            if not transient or attempt == 3:
                code = reason.split(":")[0]
                if re.fullmatch(r"(?:V4_ACTIVE_REBIND|ASTER_GLOBAL_RATE_BUDGET)_[A-Z0-9_]{1,85}", code):
                    raise ValueError(code) from None
                raise
            gate.require(read_known_file(STATE, 1000) == original, "V4_REPAIR_LINEAGE_STATE_CHANGED")
            time.sleep(2 * (attempt + 1))


def inspected_refresh_residue(path, expected):
    metadata, raw = read_known_file(path, 0)
    if metadata is None:
        return None
    gate.require(metadata == {"uid": 0, "gid": 0, "mode": 0o644, "sha256": FAILED_REFRESH_UNIT_SHA256}
                 and raw == expected and quiescent(REFRESH + ".service"),
                 "V4_REPAIR_REFRESH_RESIDUE_UNRECOGNIZED")
    return raw


def verify_runtime_permit():
    tsx = gate._validate_tsx_runtime_for_release(release=RELEASE, tsx=RELEASE / "node_modules/.bin/tsx")
    script = """
import { readRunnerOrderPermit } from "./lib/runner-order-permit.ts";
async function main() {
  const [sha, plan, approval] = process.argv.slice(1);
  await readRunnerOrderPermit({runtimeSha:sha,runner:"V12_V4",scope:"V12_V4",
    operation:"V12_V4_SCOPED_ORDER_ENABLE",planSha256:plan,approvalId:approval});
  console.log("V4_REPAIR_RUNTIME_PERMIT_VALID");
}
main().catch(() => {process.exitCode = 1;});
"""
    result = subprocess.run(["/usr/sbin/runuser", "-u", "deploy", "--", "/usr/bin/node", str(tsx),
                             "-e", script, SOURCE, CHILD_PLAN, BUNDLE_GOAL],
                            cwd=RELEASE, env={"PATH": "/usr/bin:/bin"}, text=True,
                            capture_output=True, timeout=20, check=False)
    gate.require(result.returncode == 0 and result.stdout.strip() == "V4_REPAIR_RUNTIME_PERMIT_VALID",
                 "V4_REPAIR_RUNTIME_PERMIT_READBACK_FAILED")


def read_token():
    gate.require(select.select([sys.stdin], [], [], 55)[0], "V4_REPAIR_FRESH_SIGNATURE_TIMEOUT")
    token = sys.stdin.readline(16386).strip()
    gate.require(re.fullmatch(r"[A-Za-z0-9+/]{1,16382}={0,2}", token), "V4_REPAIR_SIGNATURE_INVALID")
    return token


def interrupted(_signal, _frame):
    raise RuntimeError("V4_REPAIR_INTERRUPTED")


def main():
    candidate, run, ci, campaign, mode, identifier = sys.argv[1:]
    gate.require(os.geteuid() == 0 and gate.SHA_RE.fullmatch(candidate) and gate.RUN_ID_RE.fullmatch(run)
                 and gate.RUN_ID_RE.fullmatch(ci) and gate.SHA256_RE.fullmatch(campaign)
                 and mode in ("preflight", "execute") and re.fullmatch(r"[a-f0-9]{32}", identifier),
                 "V4_REPAIR_ROOT_ARGUMENTS_INVALID")
    stage = Path(__file__).resolve().parent
    gate.trusted_dir(stage, 0o700)
    raw = immutable_bytes(stage / "plan.json", 0o400)
    plan_digest = gate.sha256(raw)
    flags = os.O_RDONLY | os.O_NOFOLLOW
    with os.fdopen(os.open(boot.OPS / "deployment-execution.lock", flags), "rb") as lock:
        fd = lock.fileno()
        acquire_deployment_lock(fd)
        repair = Repair(raw, immutable_bytes(stage / "bundle-plan.json", 0o400))
        repair.confirm_release()
        hashes = admission.verify_v4(identifier, repair.bundle, BUNDLE, gate._now_ms(), control=CONTROL, plan=ISSUANCE, source=SOURCE)
        proof = admission.packet_directory(admission.V4_PROOFS, SOURCE + "-" + identifier)
        repair.signed_flat()
        if mode == "preflight":
            emit("V4_REPAIR_PREFLIGHT_PASS", sourceSha=SOURCE, ordersEnabled=False, **COUNTERS)
            return
        signed = authorize(read_token(), candidate, run, ci, campaign, plan_digest, consume=True)
        signal.signal(signal.SIGTERM, interrupted)
        signal.signal(signal.SIGINT, interrupted)
        TRANSACTIONS.mkdir(mode=0o700, exist_ok=True)
        gate.trusted_dir(TRANSACTIONS, 0o700)
        directory = TRANSACTIONS / run
        directory.mkdir(mode=0o700)
        try:
            with renewal_lease(run) as lease:
                repair.capture(directory, lease)
            repair.prepare(proof, hashes, signed)
            repair.warm(fd)
            emit("V4_REPAIR_READY_FOR_FRESH_SIGNATURE", sourceSha=SOURCE, cycles=repair.cycles)
            final_token = read_token()
            with renewal_lease(run) as lease:
                def check_signature():
                    current = authorize(final_token, candidate, run, ci, campaign, plan_digest, consume=True)
                    gate.require(current["nonce"] != signed["nonce"], "V4_REPAIR_REUSED_SIGNATURE")
                digest = repair.publish(lease, check_signature)
        except RenewalUnsettled:
            raise
        except BaseException:
            if not repair.committed and repair.drained:
                with renewal_lease(run) as lease:
                    try:
                        repair.rollback(lease)
                    except BaseException as error:
                        raise RenewalUnsettled("V4_REPAIR_ROLLBACK_NEEDS_RECONCILIATION") from error
            raise
        emit("V4_REPAIR_COMMITTED", sourceSha=SOURCE, cycles=repair.cycles, pid=int(repair.runtime["MainPID"]),
             bootSha256=digest, holdSha256=HOLD, ordersEnabled=True, **COUNTERS)


if __name__ == "__main__":
    try:
        main()
    except (OSError, ValueError, RuntimeError, TypeError, KeyError, subprocess.SubprocessError) as exc:
        reason, _, scope = str(exc).partition(":")
        if reason == "BOOT_PLAN_RUNTIME_TICK_MISSING" and scope in boot.TAGS:
            reason += "_" + scope
        sys.exit(reason if re.fullmatch(r"[A-Z][A-Z0-9_]{3,125}", reason) else "V4_REPAIR_ROOT_BLOCKED_" + type(exc).__name__.upper())
