"""Private Root preparation of the exact Q102 Margin Guard cutover."""
from contextlib import contextmanager
import json
import os
from pathlib import Path
import time

import disdex_aster_capacity_boot_plan as authority
import disdex_aster_capacity_current_plan as current_plan
import disdex_aster_capacity_lineage as lineage
import disdex_aster_capacity_unit_plan as unit_plan
import disdex_hype_guard_prepared_cutover as hype
import disdex_v52_guard_prepared_cutover as v52
import disdex_h48_stop8_preactivation as hype_native
import disdex_q102_qaon7_cutover as qaon7
import disdex_runner_scoped_order_enable as gate
import disdex_stable4_pinned_boot_restore as boot
from disdex_aster_capacity_account_lease import account_lease
from disdex_aster_capacity_config_packet import immutable_bytes
from disdex_aster_capacity_joint_approval import BUNDLE_GOAL, HYPE_GOAL
from disdex_aster_capacity_native_transition import migrate_hype_journal, rebind_hype_journal
from disdex_aster_capacity_recovery_files import capture_known_files, fingerprints, read_known_file, restore_known_files, restore_one
from disdex_aster_capacity_runner_swap import RunnerCohort, switch_runner_cohort
from disdex_owner_approval import acquire_deployment_lock
from disdex_stable4_live_dd_prepare import bind_live_dd_source
from disdex_v4_budget_repair_live import ORDER_STORE

SCOPE = "QUALITY102_CAUSAL_V1"
PREVIOUS = gate.CAPACITY_V52_SOURCE_SHA
SOURCE = gate.GUARD_PEER_SOURCE_SHA
PENGU_SCOPE = "PENGU_V8"
FET_SCOPE = "FET_BRK48_RESIDUAL"
FET_MIGRATOR_SHA = "89b22c0e50cbd78488eebed11881432ac692656e37891165c6b57f05673a5510"
IDLE_SCOPE = "IDLE_PRIORITY_SHORT"
ISOLATED_NAMESPACES = {PENGU_SCOPE: "pengu", FET_SCOPE: "fet", IDLE_SCOPE: "idle"}
IDLE_CERTS = tuple(gate.PERMIT_ROOT / IDLE_SCOPE / (gate.IDLE_VOLUME_SOURCE_SHA + suffix)
                   for suffix in (".r26-operational.json", ".operator-activation.json"))
P91_PROOF = "3f144ac240edd253f1d030953ed1940acb72066aea67c2fc93b8eba23d0f91ca"
V4 = "feb2a1de035ec3f504049398876c28ccef6136f4"
V52_CAPITAL_SCHEMA = "disdex-v52-stable4-capital-recovery/v1"
V52_CAPITAL_SOURCE = gate.V52_CAPITAL_SOURCE_SHA
V52_CAPITAL_PREVIOUS = "b787a0a1e372cf3d1820bdd3d17d6c9c2caf51ba"
V52_CAPITAL_V4_COMPANION = "8d871a78f3c1632678d833653d3d91b9283b8ce2"
HOLD = "928a1c83b08c6445211639631ed69ccf7ea935741cb21786c41fc63e294322cf"
BOOT_PATH = boot.INSTALL / "plan.json"


def artifact_paths(row, suffix):
    files = [Path(name) for name, _ in row["artifacts"] if name.endswith(suffix)]
    gate.require(len(files) == 1, "Q102_GUARD_PRIOR_ARTIFACT_AMBIGUOUS")
    return files[0]


def source_row(rows, scope):
    found = [row for row in rows if row["scope"] == scope]
    gate.require(len(found) == 1, "Q102_GUARD_RUNNER_SCOPE_CHANGED")
    return found[0]


def validate_plan(plan):
    scope = plan.get("scope")
    variants = {
        SCOPE: ("disdex-q102-peer-margin-guard/v1", SOURCE, PREVIOUS),
        PENGU_SCOPE: ("disdex-pengu-p91-peer-margin-guard/v1", gate.P91_GUARD_RUNTIME, PREVIOUS),
        hype.SCOPE: ("disdex-hype-native-guard-cutover/v1", hype.SOURCE, hype.PREVIOUS),
        v52.SCOPE: ("disdex-v52-peer-margin-guard/v1", SOURCE, PREVIOUS),
        FET_SCOPE: ("disdex-fet-peer-margin-guard/v1", SOURCE, PREVIOUS),
        IDLE_SCOPE: ("disdex-idle-peer-margin-guard/v1", gate.IDLE_VOLUME_SOURCE_SHA, PREVIOUS),
    }
    gate.require(scope in variants, "SCOPED_GUARD_RUNNER_INVALID")
    schema, source, previous = variants[scope]
    if scope == v52.SCOPE and plan.get("schema") == V52_CAPITAL_SCHEMA:
        schema, source, previous = V52_CAPITAL_SCHEMA, V52_CAPITAL_SOURCE, V52_CAPITAL_PREVIOUS
    if scope == SCOPE and plan.get("schema") == qaon7.SCHEMA:
        schema, source, previous = qaon7.SCHEMA, qaon7.SOURCE, qaon7.PREVIOUS
    expected = {
        "schema": schema, "scope": scope,
        "previousSourceSha": previous, "sourceSha": source, "killSwitchSha256": HOLD,
        "ordersEnabled": True,
    }
    required = {"bootSha256", "pinsSha256", "currentPlanSha256", "childPlanSha256", "executorsSha256"}
    if scope == IDLE_SCOPE:
        required.add("idleVolumeStateSha256")
    if schema == qaon7.SCHEMA:
        required.add("fetBindingSha256")
    gate.require(set(plan) == set(expected) | required and all(plan[k] == v for k, v in expected.items())
                 and all(gate.SHA256_RE.fullmatch(plan[k]) for k in required - {"executorsSha256"}),
                 "Q102_GUARD_EXACT_PLAN_REQUIRED")
    if schema == V52_CAPITAL_SCHEMA:
        gate.require(plan["childPlanSha256"] == v52_capital_child_plan(plan),
                     "V52_CAPITAL_CHILD_PLAN_MISMATCH")
    if schema == qaon7.SCHEMA:
        gate.require(plan["childPlanSha256"] == qaon7.child_order_plan(plan), "QAON7_CHILD_ORDER_PLAN_MISMATCH")


def companion_source(plan):
    if plan.get("schema") == qaon7.SCHEMA:
        return qaon7.V4_COMPANION
    return V52_CAPITAL_V4_COMPANION if plan.get("schema") == V52_CAPITAL_SCHEMA else V4


def v52_capital_child_plan(plan):
    return gate.sha256(gate.canonical({
        "schema": "disdex-v52-stable4-capital-order-plan/v1",
        "target": gate.DEPLOYMENT_TARGET,
        "scope": v52.SCOPE,
        "operation": "V52_SCOPED_ORDER_ENABLE",
        "sourceSha": plan["sourceSha"],
        "previousSourceSha": plan["previousSourceSha"],
        "killSwitchSha256": plan["killSwitchSha256"],
        "ordersEnabled": True,
        "dailyLossPct": 3.5,
    }))


def read_plan_artifact(path):
    meta, raw = read_known_file(path, 0)
    mode = 0o600 if path == current_plan.CURRENT_PLAN else 0o444
    gate.require(meta is not None and raw and meta["uid"] == meta["gid"] == 0 and meta["mode"] == mode,
                 "Q102_GUARD_ROOT_PLAN_METADATA_CHANGED")
    return meta, raw


def coherent_baseline(plan):
    validate_plan(plan)
    scope, source = plan["scope"], plan["sourceSha"]
    current = {}
    for path, field in ((BOOT_PATH, "bootSha256"), (boot.PINS, "pinsSha256"),
                        (current_plan.CURRENT_PLAN, "currentPlanSha256")):
        _, raw = read_plan_artifact(path)
        gate.require(gate.sha256(raw) == plan[field], "Q102_GUARD_ROOT_BASELINE_CHANGED")
        current[path] = raw
    before = boot.load_plan(BOOT_PATH)
    gate.require(before == json.loads(current[BOOT_PATH]) and before["holdSha256"] == HOLD,
                 "Q102_GUARD_BOOT_CHANGED")
    target = source_row(before["runners"], scope)
    gate.require(target["sha"] == plan["previousSourceSha"]
                 and source_row(before["runners"], "V12_V4")["sha"] == companion_source(plan),
                 "Q102_GUARD_PREDECESSOR_CHANGED")
    if plan["schema"] == V52_CAPITAL_SCHEMA:
        v52.require_legacy_writers_quiescent()
    boot.verify_shared(before)
    states = boot.verify_units(before)
    gate.require(all(s["ActiveState"] == "active" and s["SubState"] == "running"
                     and int(s["MainPID"]) > 0 for s in states.values()), "Q102_GUARD_PEERS_NOT_READY")
    return current, before, target, states


def scope_launch_environment(scope, source, child_plan_hash, permit_path):
    raw = gate.build_env(runner=scope, source_sha=source, plan_sha256=child_plan_hash,
                         approval_id=BUNDLE_GOAL, permit=permit_path)
    if scope == v52.SCOPE:
        # This last EnvironmentFile overrides legacy V52 values before the
        # launch shell execs Python and before Root inspects MainPID.
        raw += ("\n".join(gate.CANONICAL_MARGIN_GUARD_ENV) + "\n").encode("ascii")
    return raw


def compile_scope(plan, plan_hash, *, now, nonce_digest):
    """Compile the exact successor and any explicitly bound peer configuration."""
    current, before, prior, states = coherent_baseline(plan)
    scope, source = plan["scope"], plan["sourceSha"]
    previous = plan["previousSourceSha"]
    if scope == hype.SCOPE:
        marker, artifact_hashes = hype.private_permit(v4=V4, hold=HOLD, now=now)
        targets, units, retained = unit_plan.render_unit_layout(
            {"releases": {"hype": {"sha": source}}}, before, {"runners": []}, hype.CERT_PLAN,
            canonical_margin_guard=True, scopes=[scope])
        activation = permit_path = hype.PERMIT_PATH
        artifacts = {}
    else:
        prior_permit_path = artifact_paths(prior, ".order-enable.json")
        marker_path = artifact_paths(prior, ".active.json")
        prior_permit, prior_marker = map(boot.read_obj, (prior_permit_path, marker_path))
        gate.require(prior_permit["approvalId"] == prior_marker["approvalId"] == BUNDLE_GOAL
                     and prior_permit["approvedSha"] == previous and prior_permit["ordersEnabled"] is True
                     and prior_permit["runner"] == prior_permit["scope"] == scope
                     and prior_permit["bundleActivationPlanSha256"] == prior_marker["executionPlanSha256"]
                     and min(prior_permit["expiresAt"], prior_marker["expiresAt"]) > now + 600_000,
                     "Q102_GUARD_OLD_AUTHORITY_CHANGED")
        spec = gate.RUNNER_SPECS[scope]
        row = {"runner": scope, "sourceSha": source, "previousSourceSha": previous,
               "scope": scope, "operation": spec["operation"], "unitTemplate": spec["unit_template"],
               "planSha256": plan["childPlanSha256"]}
        permit = gate.build_runner_permit(
            approval_record={"id": BUNDLE_GOAL, "ordersEnabled": True}, runner=scope, source_sha=source,
            plan_sha256=row["planSha256"], scope=scope, operation=spec["operation"],
            kill_switch=gate._read_hold_for_source(companion_source(plan))[0], kill_switch_sha256=HOLD,
            nonce_sha256=nonce_digest, issued_at=now,
            expires_at=min(prior_permit["expiresAt"], prior_marker["expiresAt"], now + 30 * 86_400_000),
        )
        permit.update(schema=gate.BUNDLE_PERMIT_SCHEMA, bundleActivationPlanSha256=plan_hash)
        marker = authority.render_scoped_activation(prior_marker, [row], {scope: permit}, plan_hash, now)
        locations = gate._permit_locations(scope, source)
        sibling_permit = str(locations["permit_module"])
        artifacts = {
            locations["permit"]: gate.canonical(permit),
            locations["permit_module"]: authority.candidate_authority_source(source, "lib/runner-order-permit.ts"),
            locations["env"]: scope_launch_environment(scope, source, row["planSha256"], locations["permit"]),
            locations["overlay_source"]: gate.build_common_kill_switch_overlay(
                authority.candidate_authority_source(source, gate.COMMON_MODULE),
                runner=scope, permit_module_path=sibling_permit),
        }
        if scope in gate.V96_PERMIT_RUNNERS:
            artifacts[locations["v96_overlay"]] = gate.build_v96_kill_switch_overlay(
                authority.candidate_authority_source(source, gate.V96_RISK_MODULE),
                runner=scope, permit_module_path=sibling_permit)
        targets, units, retained = unit_plan.render_unit_layout(
            {}, before, {"runners": [row]}, None, canonical_margin_guard=True, scopes=[scope])
        activation = gate.PERMIT_ROOT / "bundles" / (plan_hash + ".active.json")
        permit_path = locations["permit"]
        artifact_hashes = {p: gate.sha256(b) for p, b in {**artifacts, activation: marker}.items()}
    successor = authority.build_successor_boot_plan(
        before, targets, {**retained, **{p: gate.sha256(b) for p, b in units.items()}},
        {scope: artifact_hashes}, plan_hash, scoped=True)
    fet_binding = None
    if plan.get("schema") == qaon7.SCHEMA:
        before_fet = source_row(before["runners"], FET_SCOPE)
        fet_path = qaon7.fet_pin_dropin(before_fet)
        _, old_bytes = read_plan_artifact(fet_path)
        gate.require(gate.sha256(old_bytes) == plan["fetBindingSha256"], "QAON7_FET_BINDING_BASELINE_CHANGED")
        current[fet_path] = old_bytes
        new_bytes, after_fet = qaon7.plan_fet_rebind(before_fet, old_bytes, source)
        successor["runners"] = [after_fet if item["scope"] == FET_SCOPE else item for item in successor["runners"]]
        fet_binding = (fet_path, new_bytes)
        locations = gate._permit_locations(scope, source)
        env_path = locations["env"]
        artifacts[env_path] += b"QUALITY102_QAON7_ENTRY_ENABLED=true\n"
        q102 = source_row(successor["runners"], scope)
        q102["artifacts"] = [
            [name, gate.sha256(artifacts[env_path]) if name == env_path.as_posix() else digest]
            for name, digest in q102["artifacts"]
        ]
    pins = unit_plan.build_next_pins(current[boot.PINS], before, targets, scoped=True)
    runtime_raw = current[current_plan.CURRENT_PLAN]
    runtime = json.loads(runtime_raw)
    gate.require(runtime["runners"][scope] == plan["previousSourceSha"], "Q102_GUARD_CURRENT_PLAN_CHANGED")
    expected = {row["scope"]: row["sha"] for row in before["runners"] + before["safety"]}
    gate.require(runtime["runners"] == expected, "Q102_GUARD_CURRENT_PLAN_PINS_MISMATCH")
    successor_runtime = current_plan.rebind(runtime_raw, {**expected, scope: source}, plan["currentPlanSha256"])
    return {"before": before, "after": successor, "states": states, "markerPath": activation,
            "marker": marker, "units": units, "targets": targets, "preserved": retained, "artifacts": artifacts, "permitPath": permit_path,
            "pins": pins, "runtime": successor_runtime, "current": current, "fetBinding": fet_binding}


def verify_scope_namespace(scope, source, candidate, *, create=False):
    name = ISOLATED_NAMESPACES.get(scope)
    planned_dirs = ()
    if name:
        inputs = {"releases": {"peers": {"sha": source}}, "namespaceScopes": [name]}
        unit_plan.prepare_runtime_namespace_directories(inputs, create=create)
        if not create:
            planned_dirs = unit_plan.runtime_namespace_directories(inputs)
    unit_plan.verify_namespace_sources(
        candidate["targets"], candidate["units"], candidate["preserved"],
        planned_files=() if create else candidate["artifacts"], planned_dirs=planned_dirs,
    )


def verify_flat_fet(source):
    state, _ = gate.read_json(gate.FET_STATE_PATH)
    gate._validate_flat_fet_state_for_lineage(state, from_sha=PREVIOUS, to_sha=source)
    immutable_bytes(gate.RELEASE_ROOT / source / "scripts/disdex-flat-state-sha-migrate.ts",
                    release_digest=FET_MIGRATOR_SHA)


def read_qaon7_fet_state():
    metadata, raw = read_known_file(gate.FET_STATE_PATH, 1000)
    gate.require(metadata is not None and raw is not None
                 and metadata["uid"] == metadata["gid"] == 1000 and metadata["mode"] == 0o600,
                 "QAON7_FET_STATE_UNTRUSTED")
    gate._validate_flat_fet_state_for_lineage(json.loads(raw), from_sha=qaon7.FET_SHA,
                                             to_sha=qaon7.FET_SHA, require_change=False)
    return metadata["sha256"]


def idle_volume_review_recovery(plan):
    metadata, raw = read_known_file(gate.IDLE_LIVE_STATE_PATH, 1000)
    state = json.loads(raw)
    gate.require(metadata["uid"] == metadata["gid"] == 1000 and metadata["mode"] == 0o600
                 and metadata["sha256"] == plan["idleVolumeStateSha256"]
                 and state["manualReview"] == "IDLE_RUNNER_FAIL_CLOSED:IDLE_VOLUME_MEDIAN_INVALID"
                 and not state.get("pendingOrder") and not state.get("manualReviewReason") and not state.get("executionReview")
                 and not state.get("bootstrapRequired"), "IDLE_VOLUME_REVIEW_PROOF_CHANGED")
    successor = {**state, "manualReview": None}
    gate._validate_idle_flat_lineage(successor, PREVIOUS)
    return metadata, raw, gate.canonical(successor)


def validate_target_artifacts(scope, source, candidate):
    paths = set(candidate["artifacts"]) | set(candidate["units"]) | {candidate["markerPath"]}
    existing = {path for path in paths if path.exists() or path.is_symlink()}
    if not existing:
        return existing
    gate.require(scope == v52.SCOPE, "Q102_GUARD_TARGET_ALREADY_CONFIGURED")
    locations = gate._permit_locations(scope, source)
    reusable = {locations["permit_module"], locations["overlay_source"]}
    gate.require(existing <= reusable, "Q102_GUARD_TARGET_ALREADY_CONFIGURED")
    status = boot.run_state(candidate["targets"][scope][1])
    gate.require(status["ActiveState"] == "inactive" and status["MainPID"] == "0",
                 "V52_GUARD_PREPARED_UNIT_RUNNING")
    for path in existing:
        gate.trusted_dir(path.parent)
        gate.root_immutable(path, mode=0o444)
        gate.require(path.read_bytes() == candidate["artifacts"][path], "V52_GUARD_PREPARED_ARTIFACT_CHANGED")
    return existing


def immutable_stage_for_q102(plan, plan_hash):
    """Read only. Source identity, active peer topology and signed flatness are verified before mutation."""
    scope, source = plan["scope"], plan["sourceSha"]
    now = gate._now_ms()
    candidate = compile_scope(plan, plan_hash, now=now, nonce_digest="1" * 64)
    validate_target_artifacts(scope, source, candidate)
    gate._validate_candidate_source_for_readiness(source)
    qaon7_readback = {}
    if plan.get("schema") == qaon7.SCHEMA:
        lineage.read_flat_q102(qaon7.PREVIOUS)
        read_qaon7_fet_state()
        verify_scope_namespace(scope, source, candidate)
        gate.require(not qaon7.LIFECYCLE.exists() and not qaon7.LIFECYCLE.is_symlink(),
                     "QAON7_LIFECYCLE_ALREADY_PRESENT")
        qaon7.verify_fet_owner_process(int(candidate["states"][FET_SCOPE]["MainPID"]), qaon7.PREVIOUS)
        qaon7_readback = {"qaon7MetricHistoryOverlap": qaon7.verify_runtime_history(source, now),
                         "fetSourceSha": qaon7.FET_SHA, "fetPreviousQ102Pin": qaon7.PREVIOUS}
    elif scope == hype.SCOPE:
        verify_scope_namespace(scope, source, candidate)
        hype.empty_successor_journal()
        prior = hype.read_flat_journal(hype.PREVIOUS)
        rebind_hype_journal(prior, hype.PREVIOUS, hype.SOURCE)
        gate._wait_for_live_dd_observer(source, "HYPE")
    elif scope == v52.SCOPE:
        v52.read_flat_state(plan["previousSourceSha"])
        gate._verified_v52_bridge_sha256(gate.RELEASE_ROOT / source, allow_bundle_gid_normalization=True)
        verify_scope_namespace(scope, source, candidate)
    elif scope == FET_SCOPE:
        verify_scope_namespace(scope, source, candidate)
        verify_flat_fet(source)
    elif scope == IDLE_SCOPE:
        verify_scope_namespace(scope, source, candidate)
        idle_volume_review_recovery(plan)
        gate._read_idle_flat_lineage(source, residual=True)
        gate.require(all(not path.exists() and not path.is_symlink() for path in IDLE_CERTS),
                     "IDLE_GUARD_NEW_AUTHORITY_ALREADY_PRESENT")
    elif scope == PENGU_SCOPE:
        verify_scope_namespace(scope, source, candidate)
        lineage.read_flat_pengu(PREVIOUS)
        lineage.verify_pengu_p91_protection(source, P91_PROOF)
    else:
        lineage.read_flat_q102(PREVIOUS)
    gate._validate_shared_safety()
    companion = companion_source(plan)
    gate._wait_for_live_dd_observer(companion, "V4")
    signed = gate._safe_flat_get(gate.RELEASE_ROOT / companion)
    gate.require(signed["positions"] == signed["orders"] == 0, "Q102_GUARD_SIGNED_FLAT_REQUIRED")
    return {"scope": scope, "sourceSha": source, "signedFlat": signed, "ordersSent": 0,
            "cancelsSent": 0, "positionChangesSent": 0, **qaon7_readback}

def execute(plan, plan_hash, run, first, final, deployment_fd):
    """Swap the selected Runner and publish its activation after warmup."""
    scope, source = plan["scope"], plan["sourceSha"]
    companion = companion_source(plan)
    is_pengu = scope == PENGU_SCOPE
    is_hype = scope == hype.SCOPE
    is_v52 = scope == v52.SCOPE
    is_fet = scope == FET_SCOPE
    is_idle = scope == IDLE_SCOPE
    is_qaon7 = plan["schema"] == qaon7.SCHEMA
    dd_runner = {SCOPE: "Q102", PENGU_SCOPE: "PENGU", hype.SCOPE: "HYPE", v52.SCOPE: "V52", FET_SCOPE: "FET", IDLE_SCOPE: "IDLE"}[scope]
    state_path = {SCOPE: lineage.Q102_STATE, PENGU_SCOPE: lineage.PENGU_STATE, hype.SCOPE: hype.JOURNAL, v52.SCOPE: v52.STATE,
                  FET_SCOPE: gate.FET_STATE_PATH, IDLE_SCOPE: gate.IDLE_LIVE_STATE_PATH}[scope]
    config = compile_scope(plan, plan_hash, now=gate._now_ms(),
                           nonce_digest=gate.sha256(first["nonce"].encode("ascii")))
    reused = validate_target_artifacts(scope, source, config)
    before, after, states = config["before"], config["after"], config["states"]
    old = source_row(before["runners"], scope)
    row = source_row(after["runners"], scope)
    selected = [scope, FET_SCOPE] if is_qaon7 else [scope]
    peers = {**before, "runners": [r for r in before["runners"] if r["scope"] not in selected]}
    cohort = RunnerCohort(before, after, scopes=selected, deferred_fet_owner_rebind=is_qaon7)
    marker = config["markerPath"]
    directories = {SCOPE: "q102-guard-cutover", PENGU_SCOPE: "pengu-p91-guard-cutover",
                   hype.SCOPE: "hype-native-guard-cutover", v52.SCOPE: "v52-guard-cutover",
                   FET_SCOPE: "fet-guard-cutover", IDLE_SCOPE: "idle-guard-cutover"}
    directory = boot.OPS / directories[scope]
    directory.mkdir(mode=0o700, exist_ok=True)
    gate.trusted_dir(directory, 0o700)
    transaction = directory / run
    transaction.mkdir(mode=0o700)
    mask = unit_plan.SYSTEMD / old["unit"]
    tracked = {boot.PINS, current_plan.CURRENT_PLAN, BOOT_PATH, state_path, mask}
    if is_qaon7:
        fet_path, new_fet_binding = config["fetBinding"]
        tracked.update((fet_path, qaon7.LIFECYCLE))
    if is_idle:
        tracked.add(gate.IDLE_RESIDUAL_LIVE_STATE_PATH)
    mutable = sorted(tracked)
    created = {}
    recovery = None
    masked = False
    cycles = []
    initial_pengu_state = None
    stopped_fet_state_sha = None
    latest = {}
    binding_path = Path("/etc/disdex/stable4-live-dd-bindings") / dd_runner / (source + ".json")

    def no_new_authority():
        return not marker.exists() and not marker.is_symlink()

    def safe():
        boot.verify_shared(before)
        if is_qaon7 and recovery is None:
            qaon7.verify_fet_owner_process(int(states[FET_SCOPE]["MainPID"]), qaon7.PREVIOUS)
            read_qaon7_fet_state()
        if plan["schema"] == V52_CAPITAL_SCHEMA:
            v52.require_legacy_writers_quiescent()
        peer_states = boot.verify_units(peers)
        gate.require(all(peer_states[k] == states[k] for k in peer_states), "Q102_GUARD_PEER_CHANGED")
        gate._wait_for_live_dd_observer(companion, "V4")
        return gate._safe_flat_get(gate.RELEASE_ROOT / companion)

    def capture():
        nonlocal recovery, masked
        recovery = capture_known_files(transaction / "before", mutable, 1000)
        if mask.is_file() and not mask.is_symlink():
            mask.unlink()
        gate.require(not mask.exists() and not mask.is_symlink(), "Q102_GUARD_OLD_MASK_CONFLICT")
        mask.symlink_to("/dev/null")
        masked = True
        gate.systemctl("daemon-reload")
        gate.require(boot.run_state(old["unit"])["LoadState"] == "masked", "Q102_GUARD_OLD_NOT_MASKED")

    def install(path, contents):
        gate.install_exact(path, contents)
        created[path] = contents

    def replace_known(path, contents):
        meta, raw = read_plan_artifact(path)
        gate.require(raw == config["current"][path], "Q102_GUARD_ROOT_BASELINE_CHANGED")
        restore_one(path, contents, {key: meta[key] for key in ("uid", "gid", "mode")})
        gate.require(read_plan_artifact(path)[1] == contents, "Q102_GUARD_ROOT_PLAN_READBACK_MISMATCH")

    def prepare():
        nonlocal initial_pengu_state, stopped_fet_state_sha
        release = gate.RELEASE_ROOT / source
        gate.normalize_release_directory_permissions(release)
        gate.normalize_release_marker_permissions(release / ".disdex-release-sha")
        gate.normalize_common_module_permissions(release / gate.COMMON_MODULE)
        if is_v52:
            gate._normalize_bundle_v52_bridge_metadata(release)
        gate._validate_candidate_source(source)
        gate.require(validate_target_artifacts(scope, source, config) == reused,
                     "Q102_GUARD_TARGET_CONFIGURATION_CHANGED")
        for path, contents in {**config["units"], **config["artifacts"]}.items():
            if path not in reused:
                install(path, contents)
        binding_exists = binding_path.exists()
        bind_live_dd_source(source, dd_runner, HYPE_GOAL if is_hype else BUNDLE_GOAL)
        if not binding_exists:
            created[binding_path] = binding_path.read_bytes()
        gate._wait_for_live_dd_observer(source, dd_runner)
        venue = safe()
        gate.require(0 <= gate._now_ms() - venue["observedAt"] <= 120_000, "Q102_GUARD_SIGNED_FLAT_STALE")
        if is_hype:
            verify_scope_namespace(scope, source, config, create=True)
            hype.empty_successor_journal()
            gate.prepare_h48_runtime_evidence(source)
            migrate_hype_journal(hype.PREVIOUS, hype.SOURCE)
        elif is_v52:
            v52.read_flat_state(plan["previousSourceSha"])
            verify_scope_namespace(scope, source, config, create=True)
        elif is_fet:
            verify_scope_namespace(scope, source, config, create=True)
            verify_flat_fet(source)
            gate._migrate_flat_fet_state_if_needed(source_sha=source, venue=venue,
                                                    backup_path=transaction / "fet-before.json")
        elif is_idle:
            verify_scope_namespace(scope, source, config, create=True)
            with account_lease(V4, run) as review_lease:
                try:
                    venue = safe()
                    metadata, raw, cleared = idle_volume_review_recovery(plan)
                    path = gate.IDLE_LIVE_STATE_PATH
                    gate.require(read_known_file(path, 1000) == (metadata, raw)
                                 and venue["orders"] == venue["positions"] == 0,
                                 "IDLE_VOLUME_REVIEW_CHANGED_BEFORE_WRITE")
                    review_lease.assert_held()
                    restore_one(path, cleared, metadata)
                finally:
                    review_lease.release()
            for residual, name in ((False, "idle-before.json"), (True, "idle-residual-before.json")):
                gate._migrate_idle_execution_lineage(source_sha=source, venue=venue, residual=residual,
                                                     backup_path=transaction / name)
            approval = gate._read_bundle_approval_store(
                ORDER_STORE, BUNDLE_GOAL, run_id=run, now_ms=gate._now_ms(),
            )
            gate.require(all(not p.exists() and not p.is_symlink() for p in IDLE_CERTS),
                         "IDLE_GUARD_NEW_AUTHORITY_ALREADY_PRESENT")
            _, raw, digest = gate._read_hold_for_source(source)
            gate.require(digest == HOLD, "IDLE_GUARD_HOLD_CHANGED")
            evidence = {"runner": scope, "sourceSha": source, "planSha256": plan["childPlanSha256"],
                        "holdRaw": raw, "killSwitchSha256": HOLD}
            try:
                gate._issue_idle_r26_operational(evidence, approval, run)
            finally:
                for path in IDLE_CERTS:
                    if path.exists() and not path.is_symlink():
                        gate.root_immutable(path, mode=0o444)
                        created[path] = path.read_bytes()
        elif is_pengu:
            verify_scope_namespace(scope, source, config, create=True)
            initial_pengu_state, _ = lineage.read_flat_pengu(PREVIOUS)
            lineage.verify_pengu_p91_protection(source, P91_PROOF)
        elif is_qaon7:
            stopped_fet_state_sha = read_qaon7_fet_state()
            verify_scope_namespace(scope, source, config, create=True)
            qaon7.verify_runtime_history(source, gate._now_ms())
            gate.require(not qaon7.LIFECYCLE.exists() and not qaon7.LIFECYCLE.is_symlink(),
                         "QAON7_LIFECYCLE_ALREADY_PRESENT")
            lineage._migrate_flat_q102(qaon7.PREVIOUS, source, transaction / "q102-before.json")
            restore_one(qaon7.LIFECYCLE, qaon7.EMPTY_LIFECYCLE, {"uid": 1000, "gid": 1000, "mode": 0o600})
            replace_known(fet_path, new_fet_binding)
        else:
            lineage.migrate_q102(PREVIOUS, source, transaction / "q102-before.json")
        replace_known(boot.PINS, config["pins"])
        replace_known(current_plan.CURRENT_PLAN, config["runtime"])
        gate.systemctl("daemon-reload")
        gate.require(no_new_authority(), "Q102_GUARD_PREMATURE_AUTHORITY")

    def wait_cycles():
        status = boot.run_state(row["unit"])
        pid = int(status["MainPID"])
        floor = boot.process_start_floor(status, 0)
        process_env = (Path("/proc") / str(pid) / "environ").read_bytes().split(b"\0")
        expected_env = gate.CANONICAL_MARGIN_GUARD_ENV
        if is_qaon7:
            expected_env += ("QUALITY102_QAON7_ENTRY_ENABLED=true",)
        if is_pengu:
            expected_env += ("DISDEX_STABLE4_PENGU_ENTRY_POLICY=P91",)
        for assignment in expected_env:
            key = assignment.split("=", 1)[0].encode() + b"="
            gate.require([x for x in process_env if x.startswith(key)] == [assignment.encode()],
                         "Q102_GUARD_RUNTIME_PATH_MISMATCH")
        deadline = time.monotonic() + 1200
        acquire_deployment_lock(deployment_fd, shared=True)
        try:
            while len(cycles) < 3 and time.monotonic() < deadline:
                cohort.successor_is_active()
                current_status = boot.run_state(row["unit"])
                gate.require(current_status["MainPID"] == status["MainPID"]
                             and current_status["NRestarts"] == status["NRestarts"]
                             and no_new_authority(), "Q102_GUARD_SUCCESSOR_CHANGED")
                if is_hype:
                    stamp = hype_native.read_tick(source, floor, pid)
                else:
                    stamp = boot.tick_at(row, pid, floor, capture=latest)
                if stamp and (not cycles or stamp > cycles[-1]):
                    if not is_hype:
                        tick = latest[scope]
                        gate.require(tick.get("newOrdersAllowed") is False, "Q102_GUARD_WARMUP_ORDERS_ALLOWED")
                    cycles.append(stamp)
                if len(cycles) < 3:
                    time.sleep(4)
        finally:
            acquire_deployment_lock(deployment_fd)
        gate.require(len(cycles) == 3, "Q102_GUARD_TICKS_NOT_VERIFIED")

    def restore():
        for path, contents in reversed(tuple(created.items())):
            gate.root_immutable(path)
            gate.require(path.read_bytes() == contents, "Q102_GUARD_ROLLBACK_ARTIFACT_CHANGED")
            path.unlink()
        if masked:
            gate.require(mask.is_symlink() and os.readlink(mask) == "/dev/null", "Q102_GUARD_ROLLBACK_MASK_CHANGED")
            mask.unlink()
        if recovery:
            restore_known_files(transaction / "before", mutable, recovery, fingerprints(mutable, 1000), 1000)
        gate.systemctl("daemon-reload")

    staged_after = {**after, "runners": [
        {**entry, "artifacts": [(name, digest) for name, digest in entry["artifacts"] if name != str(marker)]}
        if entry["scope"] == scope else entry for entry in after["runners"]
    ]}

    def publish(lease):
        gate.require(no_new_authority() and len(cycles) == 3, "Q102_GUARD_PREMATURE_PUBLISH")
        lease.assert_held()
        final()
        verified = safe()
        gate.require(0 <= gate._now_ms() - verified["observedAt"] <= 120_000, "Q102_GUARD_FINAL_WITNESS_STALE")
        cohort.successor_is_active()
        lease.assert_held()
        if is_v52:
            v52_state = v52.read_flat_state(source)
            if plan["schema"] == V52_CAPITAL_SCHEMA:
                v52.verify_recovered_capital(v52_state, cycles[0], gate._now_ms())
        if is_pengu:
            current_pengu_state, _ = lineage.read_flat_pengu((PREVIOUS, source))
            for key in ("riskOverlay", "cooldownUntilTs"):
                gate.require(current_pengu_state.get(key) == initial_pengu_state.get(key),
                             "PENGU_P91_GUARD_RISK_STATE_CHANGED")
            lineage.verify_pengu_p91_protection(source, P91_PROOF)
        if is_qaon7:
            lineage.read_flat_q102(source)
            gate.require(read_known_file(qaon7.LIFECYCLE, 1000)[1] == qaon7.EMPTY_LIFECYCLE,
                         "QAON7_WARMUP_LIFECYCLE_CHANGED")
            gate.require(read_qaon7_fet_state() == stopped_fet_state_sha, "QAON7_FET_STATE_CHANGED_DURING_REBIND")
            cohort.resume_rebound_fet()
            pid = int(boot.run_state(source_row(after["runners"], FET_SCOPE)["unit"])["MainPID"])
            qaon7.verify_fet_owner_process(pid, source)
            gate.require(pid != int(states[FET_SCOPE]["MainPID"]), "QAON7_FET_REBIND_PID_UNCHANGED")
        predicted_states = boot.verify_units(staged_after)
        gate._wait_for_live_dd_observer(source, dd_runner)
        replace_known(BOOT_PATH, gate.canonical(after))
        if is_hype:
            hype.read_flat_journal(hype.SOURCE)
            raw, _ = hype.private_permit(v4=V4, hold=HOLD, now=gate._now_ms())
            gate.require(raw == config["marker"], "H48_GUARD_PRIVATE_PERMIT_CHANGED")
            hype.install_prepared_permit(raw)
        else:
            gate._publish_bundle_activation(marker, config["marker"], plan_sha256=plan_hash)
        current_states = boot.verify_units(after)
        gate._wait_for_live_dd_observer(source, dd_runner)
        return {"status": "CAPACITY_JOINT_AUTHORITY_COMMITTED", "scope": scope, "sourceSha": source,
                "pid": int(current_states[scope]["MainPID"]), "cycles": cycles, "ordersEnabled": True,
                "holdSha256": HOLD, "ordersSent": 0, "cancelsSent": 0, "positionChangesSent": 0,
                **({"fetPid": int(current_states[FET_SCOPE]["MainPID"]), "fetQ102Pin": source} if is_qaon7 else {})}

    @contextmanager
    def hold_account():
        with account_lease(companion, run) as lease:
            yield lease

    def rollback_flat():
        boot.verify_shared(before)
        return gate._safe_flat_get(gate.RELEASE_ROOT / companion)

    return switch_runner_cohort(cohort, hold_account, signed_flat=safe, capture=capture, prepare=prepare,
                                verify_cycles=wait_cycles, publish=publish, restore=restore,
                                rollback_allowed=no_new_authority,
                                rollback_flat=rollback_flat if is_idle or is_v52 or is_fet or is_qaon7 else None)

def main():
    import os
    import re
    import sys

    from disdex_v4_budget_repair_live import authorize, emit, read_token

    candidate, run, ci, campaign, mode = sys.argv[1:]
    gate.require(os.geteuid() == 0 and gate.SHA_RE.fullmatch(candidate) and gate.RUN_ID_RE.fullmatch(run)
                 and gate.RUN_ID_RE.fullmatch(ci) and gate.SHA256_RE.fullmatch(campaign)
                 and mode in ("preflight", "execute"), "Q102_GUARD_ROOT_ARGUMENTS_INVALID")
    stage = Path(__file__).resolve().parent
    gate.trusted_dir(stage, 0o700)
    raw = immutable_bytes(stage / "plan.json", 0o400)
    plan = json.loads(raw)
    validate_plan(plan)
    manifest = plan["executorsSha256"]
    gate.require(Path(__file__).name in manifest and len(manifest) <= 40, "Q102_GUARD_EXECUTOR_MANIFEST_INVALID")
    gate.require(plan["scope"] != IDLE_SCOPE or gate.BUNDLE_IDLE_CONTROL_ISSUER in manifest,
                 "IDLE_GUARD_ISSUER_MANIFEST_REQUIRED")
    for key, digest in manifest.items():
        issuer = plan["scope"] == IDLE_SCOPE and key == gate.BUNDLE_IDLE_CONTROL_ISSUER
        gate.require((issuer or re.fullmatch(r"disdex_[a-z0-9_]+\.py", key))
                     and gate.SHA256_RE.fullmatch(digest)
                     and gate.sha256(immutable_bytes(stage / key, 0o444 if issuer else 0o400)) == digest,
                     "Q102_GUARD_EXECUTOR_CHANGED")
    plan_hash = gate.sha256(raw)

    def signature(status):
        emit(status, scope=plan["scope"], sourceSha=plan["sourceSha"])
        return authorize(read_token(), candidate, run, ci, campaign, plan_hash, consume=True, orders_enabled=True,
                         goal_id=HYPE_GOAL if plan["scope"] == hype.SCOPE else BUNDLE_GOAL)

    lock_path = boot.OPS / "deployment-execution.lock"
    boot.trusted(lock_path)
    with os.fdopen(os.open(lock_path, os.O_RDONLY | os.O_NOFOLLOW), "rb") as lock:
        acquire_deployment_lock(lock.fileno())
        proof = immutable_stage_for_q102(plan, plan_hash)
        if mode == "preflight":
            emit("Q102_GUARD_PREFLIGHT_PASS", **proof)
            return
        signed = signature("Q102_GUARD_READY_FOR_SIGNATURE")
        result = execute(plan, plan_hash, run, signed, lambda: signature("Q102_GUARD_READY_FOR_FRESH_SIGNATURE"),
                         lock.fileno())
        print(json.dumps(result, sort_keys=True), flush=True)


if __name__ == "__main__":
    import re
    import sys

    try:
        main()
    except Exception as error:
        reason = str(error).split(":")[0]
        if re.fullmatch(r"[A-Z][A-Z_0-9]{3,125}", reason):
            sys.exit(reason)
        fixed_reasons = {ImportError: "Q102_GUARD_IMPORT_ERROR", FileNotFoundError: "Q102_GUARD_FILE_MISSING",
                         KeyError: "Q102_GUARD_FIELD_MISSING", PermissionError: "Q102_GUARD_PERMISSION_ERROR"}
        sys.exit(fixed_reasons.get(type(error), "Q102_GUARD_ROOT_BLOCKED"))
