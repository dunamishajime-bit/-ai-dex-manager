"""Replace a pinned V4 capacity instance under the existing bundle purpose."""
from dataclasses import dataclass, replace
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
import disdex_v4_idle_closed_review as idle_review
from disdex_aster_capacity_boot_plan import candidate_authority_source, expected_authorities
from disdex_aster_capacity_config_packet import immutable_bytes, sync_directory
from disdex_aster_capacity_cutover_preflight import rotate_boot_plan
from disdex_aster_capacity_joint_approval import BUNDLE_GOAL, CHARTERS, NONCES, PUBLIC_KEY
from disdex_aster_capacity_native_transition import (
    V4 as OLD, V4_BUDGET_REPAIR as SOURCE, V4_LOCK_SHORTENED as LOCK_SHORTENED_V4,
    V4_GUARD_RECOVERY, V4_DD_REJECTION_REPAIR, V4_Q102_CONFIRMED_STOP_WAIT, V4_Q102_HELD_FRESHNESS,
    V4_H48_CERTIFICATE_RETRY, V4_Q102_QUOTE_WAIT, V4_BUDGET_PRIORITY_RECOVERY, V4_PEER_REVIEW_RECOVERY, V4_API_WAIT_REDUCTION,
    V4_IDLE_STALE_RECOVERY, V4_ENTRY_HOLD_RECOVERY, V4_ENTRY_ROUNDTRIP_RECOVERY, publish_v4_documents, v4_public_paths,
)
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
LIVE_PROXY = "af6a29538e31c5767842f97d4b61359aaa1dfc019d2bc5779847b0b26b2354e9"
LIVE_BROKER_RELEASES = (V4_BUDGET_PRIORITY_RECOVERY, V4_PEER_REVIEW_RECOVERY, V4_API_WAIT_REDUCTION,
                        V4_IDLE_STALE_RECOVERY, V4_ENTRY_HOLD_RECOVERY, V4_ENTRY_ROUNDTRIP_RECOVERY)
ENTRY_HOLD_ENGINE_DIGEST = "bc4484615712370f95dac5b876306a21089aec832536046aa1384ee44f78d79a"
ENTRY_ROUNDTRIP_ENGINE_DIGEST = "cd39022425836d1bdce40d6c29c81cb9eac0cb2cfcb79bc2b82410115cd3ebb5"
RECONCILED_ENTRY_ARCHIVE = boot.OPS / "dd-writer-repair" / "50495178619"
API_WAIT_ENGINE_DIGEST = "bc8b08d7846d15f6e17e6e40733553b5e1a82124b0d28e878150da861429d456"
IDLE_STALE_COMPANION_DIGESTS = {
    "lib/v12-v4-runner-engine.ts": "1700c4af47aad03db91b7f3ad2ac501896d3ec8aa97914433bd4bb0a30adc21f",
    "lib/v12-v4-peer-state-owners.ts": "873bcb2a14ef3ce457c66115239b36f293b1d89f44888498ee45609f2918692c",
}
PEER_REVIEW_COMPANION_DIGESTS = {
    "lib/v12-v4-runner-engine.ts": "ef9f5b549ccaea0e6408f9ad78277fd05468b68d8eb28e65e671f0bf68cd78e6",
    "lib/v12-v4-peer-state-owners.ts": "7b5d77448c9972750ab6fcc4b7ad27aaec2d3a0362813810469859636d0fa723",
}
LIVE_BUDGET_SOURCES = {
    "deploy/v4-staged-overlay/files/lib/disdex-aster-global-rate-budget.ts.src": "1bd850aee2da7844a1483b9c6848856aef16b2e9fdf7a37a6be95146c2417d65",
    "lib/disdex-v4-rate-budget-server.ts": "9bdb20aae2b945fea384b04b57bc9499973d31cdb6d2786c3adbf1a7292f7f9c",
    "scripts/ops/root/disdex-v4-rate-budget-broker.ts": "7e5dcd80e0354c71f44d3a2b9e7ca89cf3a3baa032120227489dddd124675cb7",
}
LIVE_BROKER_MODE = b"DISDEX_V4_BUDGET_BROKER_MODE=LIVE"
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
HYPE_CHANGED_ENGINE = "010a314ee3b73d785914c761f38230e73b3c8e26c9a570c58a8e31d9f0c07132"
HYPE_Q102_WAIT_ENGINE = "a54232a2764d454cb623ee8727bfa57a3671af3d8208ef5a28cc7b5120a33879"
HYPE_Q102_HELD_SOURCE = {
    "lib/v12-v4-runner-engine.ts": "0151d15ad82d02bc36ba3731c80ab26d082ae85238603bbe87ad988539d6defb",
    "lib/v12-v4-peer-state-owners.ts": "6a9439031f60fc23059f8682a7128c1d3a959ccf074c886d5b1653a28801d2bf",
}
QUOTE_WAIT_ENGINE_DIGEST = "9406a7724d45b6947e80ff6db225fa77a691c9f91ea05974ece28b02cd8f5354"
QUOTE_WAIT_PROOF_DIGEST = "205fee1d21a07626341167fa748893b1abd81281675af39acec9b6207ea32941"
H48_CERTIFICATE_RETRY_DIGEST = "0e145da618e5346856f763e209086bb7130d61af36b9106af8b399e577e38b40"
QUOTE_STOPPED_LEDGER_DIGEST = "fe29f7cd097d39e5e7f54081abfc7098317fdd802b6fd422aaf1b417284b99ca"
AVAX_SIGNED_CLOSE_AT = 1797112877300
RETRY_EXECUTOR = "disdex_v4_evidence_budget_retry.py"
HYPE_GUARD_SAFETY_SOURCE = "c5b94b99d83ceac8f64b37bddb6318f8008b50fe"
HYPE_GUARD_SUCCESSOR_SAFETY_SOURCE = "83a59606dbd20a216017b8eb10e2c7ecae40bfa0"
Q102_SETTLED_STATE_SOURCE = "349be116c47c52291d01c77ad0eeaa9e97aa6558"
Q102_SETTLEMENT_PROOF_SHA256 = "700a44bdba7f0a9cc5d058377e4a22435ebaa231589ca00f5c1ce3869387224c"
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


@dataclass(frozen=True)
class V4Transition:
    predecessor: str
    source: str
    bundle: str
    child_plan: str
    issuance: str
    issuance_control: str
    active_predecessor: bool = False

    @property
    def old_unit(self):
        return f"disdex-v12-v4@{self.predecessor}.service"

    @property
    def unit(self):
        return f"disdex-v12-v4@{self.source}.service"

    @property
    def broker(self):
        return f"disdex-v4-rate-budget-broker@{self.source}.service"

    @property
    def old_broker(self):
        return f"disdex-v4-rate-budget-broker@{self.predecessor}.service"

    @property
    def refresh(self):
        return f"disdex-v4-dynamic-evidence-refresh@{self.source}"

    @property
    def old_refresh(self):
        return f"disdex-v4-dynamic-evidence-refresh@{self.predecessor}"

    @property
    def release(self):
        return gate.RELEASE_ROOT / self.source

    @property
    def marker(self):
        return gate.PERMIT_ROOT / "bundles" / (self.bundle + ".active.json")


def stopped_transition():
    return V4Transition(OLD, SOURCE, BUNDLE, CHILD_PLAN, ISSUANCE, CONTROL)


def transition_from_plan(plan, *, active=False):
    pair = (plan.get("previousSourceSha"), plan.get("sourceSha"))
    budget_recovery = (V4_H48_CERTIFICATE_RETRY, V4_BUDGET_PRIORITY_RECOVERY)
    peer_recovery = (V4_BUDGET_PRIORITY_RECOVERY, V4_PEER_REVIEW_RECOVERY)
    idle_stale_recovery = (V4_API_WAIT_REDUCTION, V4_IDLE_STALE_RECOVERY)
    if not active and pair not in (budget_recovery, peer_recovery, idle_stale_recovery):
        return stopped_transition()
    approved = {
        (SOURCE, LOCK_SHORTENED_V4): True,
        (LOCK_SHORTENED_V4, V4_GUARD_RECOVERY): False,
        (V4_GUARD_RECOVERY, V4_DD_REJECTION_REPAIR): True,
        (V4_DD_REJECTION_REPAIR, V4_Q102_CONFIRMED_STOP_WAIT): True,
        (V4_DD_REJECTION_REPAIR, V4_Q102_HELD_FRESHNESS): False,
        (V4_Q102_HELD_FRESHNESS, V4_Q102_QUOTE_WAIT): False,
        (V4_Q102_QUOTE_WAIT, V4_H48_CERTIFICATE_RETRY): True,
        (V4_PEER_REVIEW_RECOVERY, V4_API_WAIT_REDUCTION): True,
        (V4_IDLE_STALE_RECOVERY, V4_ENTRY_HOLD_RECOVERY): True,
        (V4_ENTRY_HOLD_RECOVERY, V4_ENTRY_ROUNDTRIP_RECOVERY): False,
    }
    if not active:
        approved = {budget_recovery: False, peer_recovery: False, idle_stale_recovery: False}
    gate.require(pair in approved
                 and all(gate.SHA256_RE.fullmatch(str(plan.get(key))) for key in
                         ("bundlePlanSha256", "childPlanSha256", "issuancePlanSha256"))
                 and gate.SHA_RE.fullmatch(str(plan.get("issuanceControlSha"))), "V4_ACTIVE_TRANSITION_INVALID")
    return V4Transition(*pair, plan["bundlePlanSha256"], plan["childPlanSha256"],
                        plan["issuancePlanSha256"], plan["issuanceControlSha"], approved[pair])


def uses_canonical_v4_margin_guard(source):
    return source in (V4_DD_REJECTION_REPAIR, V4_Q102_CONFIRMED_STOP_WAIT,
                      V4_Q102_HELD_FRESHNESS, V4_Q102_QUOTE_WAIT, V4_H48_CERTIFICATE_RETRY,
                      *LIVE_BROKER_RELEASES)


def render_budget_broker(template, transition):
    if transition.source not in LIVE_BROKER_RELEASES:
        return template
    marker = b"[Service]\n"
    gate.require(template.count(marker) == 1 and b"DISDEX_V4_BUDGET_BROKER_MODE=" not in template,
                 "V4_REPAIR_BUDGET_BROKER_TEMPLATE_INVALID")
    return template.replace(marker, marker + b"Environment=" + LIVE_BROKER_MODE + b"\n", 1)


def verify_live_budget_broker(transition):
    state = boot.run_state(transition.broker)
    gate.require(active(state) and state["WorkingDirectory"] == str(transition.release)
                 and state["FragmentPath"] == str(SYSTEMD / transition.broker), "V4_REPAIR_LIVE_BROKER_NOT_RUNNING")
    fields = (Path("/proc") / state["MainPID"] / "environ").read_bytes().split(b"\0")
    for expected in (LIVE_BROKER_MODE, b"DISDEX_RELEASE_SHA=" + transition.source.encode("ascii")):
        key = expected.split(b"=", 1)[0] + b"="
        gate.require([field for field in fields if field.startswith(key)] == [expected], "V4_REPAIR_LIVE_BROKER_ENVIRONMENT_MISMATCH")
    gate.require(stable_identity(boot.run_state(transition.broker)) == stable_identity(state),
                 "V4_REPAIR_LIVE_BROKER_CHANGED")


def verify_canonical_v4_margin_guard_env(source, fields):
    if uses_canonical_v4_margin_guard(source):
        for key, value in gate.V4_MARGIN_GUARD_ENV.items():
            matches = [field for field in fields if field.startswith(key.encode() + b"=")]
            gate.require(matches == [f"{key}={value}".encode()], "V4_REPAIR_EFFECTIVE_MARGIN_GUARD_MISMATCH")


def refresh_retry_files_to_install(expected):
    if not any(path.exists() or path.is_symlink() for path in expected):
        return expected
    for path, raw in expected.items():
        gate.trusted_dir(path.parent, mode=0o755)
        meta, installed = read_known_file(path, 0)
        gate.require(meta and meta["uid"] == meta["gid"] == 0 and meta["mode"] == 0o444
                     and installed == raw, "V4_REPAIR_EXISTING_REFRESH_RETRY_MISMATCH")
    return {}


def expected_hype_companion_digest(transition, relative, before):
    if (transition.predecessor, transition.source) == (V4_ENTRY_HOLD_RECOVERY, V4_ENTRY_ROUNDTRIP_RECOVERY):
        return ENTRY_ROUNDTRIP_ENGINE_DIGEST if relative == "lib/v12-v4-runner-engine.ts" else before
    if (transition.predecessor, transition.source) == (V4_IDLE_STALE_RECOVERY, V4_ENTRY_HOLD_RECOVERY):
        return ENTRY_HOLD_ENGINE_DIGEST if relative == "lib/v12-v4-runner-engine.ts" else before
    if (transition.predecessor, transition.source) == (V4_API_WAIT_REDUCTION, V4_IDLE_STALE_RECOVERY):
        return IDLE_STALE_COMPANION_DIGESTS.get(relative, before)
    if (transition.predecessor, transition.source) == (V4_PEER_REVIEW_RECOVERY, V4_API_WAIT_REDUCTION):
        return API_WAIT_ENGINE_DIGEST if relative == "lib/v12-v4-runner-engine.ts" else before
    if (transition.predecessor, transition.source) == (V4_BUDGET_PRIORITY_RECOVERY, V4_PEER_REVIEW_RECOVERY):
        return PEER_REVIEW_COMPANION_DIGESTS.get(relative, before)
    if (transition.predecessor, transition.source) == (V4_Q102_QUOTE_WAIT, V4_H48_CERTIFICATE_RETRY):
        return H48_CERTIFICATE_RETRY_DIGEST if relative == "lib/v12-v4-hype-native-peer.ts" else before
    if (transition.predecessor, transition.source) == (V4_DD_REJECTION_REPAIR, V4_Q102_HELD_FRESHNESS):
        return HYPE_Q102_HELD_SOURCE.get(relative, before)
    if relative != "lib/v12-v4-runner-engine.ts":
        return before
    if transition.source == LOCK_SHORTENED_V4:
        return HYPE_CHANGED_ENGINE
    # Exact reviewed pair and exact reviewed source bytes, not a generic override.
    if (transition.predecessor, transition.source) == (V4_DD_REJECTION_REPAIR, V4_Q102_CONFIRMED_STOP_WAIT):
        return HYPE_Q102_WAIT_ENGINE
    if (transition.predecessor, transition.source) == (V4_Q102_HELD_FRESHNESS, V4_Q102_QUOTE_WAIT):
        return QUOTE_WAIT_ENGINE_DIGEST
    return before


def verified_q102_settlement_mark(foreign):
    if not isinstance(foreign, list) or len(foreign) != 1:
        return False
    row = foreign[0]
    if (row.get("owner"), row.get("symbol"), row.get("side"), row.get("qty")) != ("Q102", "FETUSDT", "SHORT", 776):
        return False
    path = Path("/etc/disdex/stable4-dd-owner-manual-close.json")
    raw = immutable_bytes(path, 0o444)
    if gate.sha256(raw) != Q102_SETTLEMENT_PROOF_SHA256:
        return False
    proof = json.loads(raw)
    events = [item for item in proof.get("proofs", []) if item.get("runner") == "Q102"]
    _, q102_raw = read_known_file(Path("/var/lib/disdex/quality102-causal-v1/state.json"), 1000)
    q102 = json.loads(q102_raw)
    return (proof.get("schema") == "stable4-dd-owner-manual-close-set/v1" and len(events) == 1
            and events[0].get("symbol") == "FETUSDT" and events[0].get("side") == "BUY"
            and events[0].get("quantity") == 776 and events[0].get("reconciliationRunId") == "48911238861"
            and q102.get("runtimeCommitSha") == Q102_SETTLED_STATE_SOURCE
            and q102.get("position") is None and q102.get("pending") is None)


def verify_expired_hype_remains_held(plan, state, *, expected_source=HYPE_GUARD_SAFETY_SOURCE):
    """Attest the existing HYPE monitor-only condition without changing its permit."""
    row = next(item for item in plan["runners"] if item["scope"] == "HYPE_TREND_LONG")
    gate.require(row["sha"] == expected_source and active(state), "V4_REPAIR_HYPE_HELD_PROCESS_MISMATCH")
    permit_path = Path(next(name for name, _ in row["artifacts"] if name.endswith(".order-enable.json")))
    permit = json.loads(immutable_bytes(permit_path, 0o444))
    now = gate._now_ms()
    gate.require(type(permit.get("expiresAt")) is int and 0 < permit["expiresAt"] <= now,
                 "V4_REPAIR_HYPE_PERMIT_NOT_EXPIRED")
    journal_path = Path("/var/lib/disdex/hype-h48/live") / expected_source / "journal.json"
    _, journal_raw = read_known_file(journal_path, 1000)
    journal = json.loads(journal_raw)
    gate.require(journal.get("sourceSha") == expected_source and journal.get("mode") == "FLAT"
                 and all(journal.get(key) is None for key in ("pending", "position", "reviewReason")),
                 "V4_REPAIR_HYPE_HELD_JOURNAL_NOT_FLAT")
    _, tick_raw = read_known_file(boot.TICKS / "hype-trend-long.json", 1000)
    tick = json.loads(tick_raw)
    gate.require(tick.get("runtimeSha") == expected_source and tick.get("runnerId") == "HYPE_TREND_LONG"
                 and tick.get("newOrdersAllowed") is False and type(tick.get("tickCompletedAt")) is int
                 and 0 <= now - tick["tickCompletedAt"] <= 300_000
                 and type(tick.get("mainPid")) is int and tick["mainPid"] > 0,
                 "V4_REPAIR_HYPE_HELD_TICK_UNVERIFIED")
    group = boot.sysctl("show", row["unit"], "-p", "ControlGroup", "--value").strip()
    process = Path("/proc") / str(tick["mainPid"])
    gate.require(group and any(line.endswith(":" + group) for line in (process / "cgroup").read_text().splitlines())
                 and (process / "cwd").resolve() == gate.RELEASE_ROOT / expected_source,
                 "V4_REPAIR_HYPE_HELD_TICK_WRITER_CHANGED")


def verified_quote_outage_mark(foreign, raw):
    """Identify the unchanged stopped ledger after the signed AVAX close.

    Account flatness is separately checked with signed GET before this check
    and under the deployment lease. No historical event is removed or edited.
    """
    if gate.sha256(raw) != QUOTE_STOPPED_LEDGER_DIGEST or not isinstance(foreign, list) or len(foreign) != 1:
        return False
    row = foreign[0]
    if (row.get("owner"), row.get("symbol"), row.get("side"), row.get("qty")) != ("Q102", "AVAXUSDT", "SHORT", 11):
        return False
    path = Path("/var/lib/disdex/quality102-causal-v1/state.json")
    meta, payload = read_known_file(path, 1000)
    if not meta:
        return False
    q102 = json.loads(payload)
    observed = q102.get("lastReconciledAt")
    now = gate._now_ms()
    return (q102.get("version") == 1 and q102.get("mode") == "LIVE"
            and q102.get("runtimeCommitSha") == Q102_SETTLED_STATE_SOURCE
            and all(q102.get(k) is None for k in
                    ("position", "pending", "pendingOrder", "manualReview", "manualReviewReason", "executionReview"))
            and type(observed) is int and AVAX_SIGNED_CLOSE_AT <= observed <= now
            and now - observed <= 2 * 3_600_000)


def verified_held_hype_for_transition(transition):
    if (transition.predecessor, transition.source) == (V4_ENTRY_HOLD_RECOVERY, V4_ENTRY_ROUNDTRIP_RECOVERY):
        return lambda plan, state: verify_expired_hype_remains_held(plan, state, expected_source=HYPE_GUARD_SUCCESSOR_SAFETY_SOURCE)
    # Past reviewed recovery contracts are unchanged. For the IDLE stale
    # repair, accept only its exact stopped predecessor and candidate.
    if (transition.source in (V4_Q102_HELD_FRESHNESS, V4_Q102_QUOTE_WAIT)
            or (not transition.active_predecessor
                and (transition.predecessor, transition.source) == (V4_API_WAIT_REDUCTION, V4_IDLE_STALE_RECOVERY))):
        return verify_expired_hype_remains_held
    return None


def verify_recovery_cohort(plan, transition):
    verify_held_hype = verified_held_hype_for_transition(transition)
    if verify_held_hype is None:
        return boot.verify_units(plan)
    states = boot.inspect_units(plan)
    for scope, state in states.items():
        if scope == "HYPE_TREND_LONG" and not state["OrderPermitCurrent"]:
            verify_held_hype(plan, state)
        else:
            gate.require(state["OrderPermitCurrent"], "V4_REPAIR_PEER_ORDER_AUTHORITY_NOT_CURRENT:" + scope)
    return states


def emit(status, **body):
    print(json.dumps({"status": status, **body}, sort_keys=True), flush=True)


def split_boot(plan, transition=None):
    transition = transition or stopped_transition()
    rows = {row["scope"]: row for row in plan["runners"]}
    gate.require(len(rows) == len(plan["runners"]) == 7 and rows.keys() == boot.TAGS.keys(),
                 "V4_REPAIR_BOOT_RUNNER_SET_INVALID")
    old = rows.pop(SCOPE)
    gate.require(old["sha"] == transition.predecessor and old["unit"] == transition.old_unit, "V4_REPAIR_OLD_PIN_CHANGED")
    return old, {**plan, "runners": list(rows.values())}


def validate_bundle(raw, old_marker, transition=None):
    transition = transition or stopped_transition()
    bundle = json.loads(raw)
    gate.require(gate.sha256(raw) == transition.bundle and bundle.get("sourceSha") == transition.source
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
            gate.require(row["sourceSha"] == transition.source and row["planSha256"] == transition.child_plan,
                         "V4_REPAIR_CHILD_PLAN_CHANGED")
        else:
            gate.require(row["sourceSha"] == old["sourceSha"] and row["planSha256"] == old["planSha256"],
                         "V4_REPAIR_PEER_AUTHORITY_CHANGED")
    return bundle


def validate_plan(raw, *, active=False):
    plan = json.loads(raw)
    transition = transition_from_plan(plan, active=active)
    schema = "disdex-v4-active-lock-cutover/v1" if active else "disdex-v4-budget-repair-cutover/v1"
    gate.require(plan.get("schema") == schema
                 and plan.get("sourceSha") == transition.source and plan.get("previousSourceSha") == transition.predecessor
                 and plan.get("scope") == SCOPE and plan.get("ordersEnabled") is True
                 and plan.get("bundlePlanSha256") == transition.bundle and plan.get("killSwitchSha256") == HOLD,
                 "V4_REPAIR_PLAN_INVALID")
    if transition.source == V4_IDLE_STALE_RECOVERY:
        idle_review.validate_plan(plan.get("idleClosedReview"))
    for key in ("bootSha256", "pinsSha256", "currentPlanSha256"):
        gate.require(gate.SHA256_RE.fullmatch(plan[key]), "V4_REPAIR_PLAN_HASH_INVALID")
    executor = Path(__file__).resolve().parent
    for name, digest in plan["executorsSha256"].items():
        gate.require(re.fullmatch(r"disdex_[a-z0-9_]+\.py", name)
                     and gate.sha256(immutable_bytes(executor / name, 0o400)) == digest,
                     "V4_REPAIR_EXECUTOR_HASH_MISMATCH")
    return plan


def authorize(token, candidate, run, ci, campaign, plan, *, consume=False, orders_enabled=True):
    now = gate._now_ms()
    rows = json.loads(read_trusted(ORDER_STORE, 8_000_000, owners=(0, 1000)))
    records = [row for row in rows if row.get("id") == BUNDLE_GOAL]
    gate.require(len(records) == 1, "V4_REPAIR_OWNER_GOAL_NOT_UNIQUE")
    row = records[0]
    claim = row.get("goalActiveClaim") or {}
    when = claim.get("claimedAt")
    gate.require(row.get("goal") == CHARTERS[BUNDLE_GOAL] and row.get("status") == "DISPATCHED"
                 and row.get("requestActor") == gate.OWNER and row.get("ordersEnabled") is True
                 and claim.get("candidateSha") == candidate and str(claim.get("runId")) == run
                 and str(claim.get("ciRunId")) == ci and claim.get("planSha256") == campaign
                 and claim.get("ordersEnabled") is orders_enabled and type(when) is int and 0 <= now - when <= 300_000,
                 "V4_REPAIR_OWNER_CLAIM_INVALID")
    gate.root_immutable(PUBLIC_KEY)
    signed = verify(token, PUBLIC_KEY, gate.REPO, candidate, gate.BUNDLE_SCOPE, gate.OWNER, plan,
                    now=now // 1000, orders_enabled=orders_enabled, nonce_dir=NONCES if consume else None)
    gate.require(signed["issuedAt"] >= when // 1000, "V4_REPAIR_OWNER_SIGNATURE_STALE")
    return signed


def stable_identity(state):
    return tuple(state[k] for k in ("ActiveState", "SubState", "MainPID", "NRestarts", "WorkingDirectory"))


def active(state):
    return state["ActiveState"] == "active" and state["SubState"] == "running" and int(state["MainPID"]) > 0


def verify_started_v4_environment(unit, release, state):
    identity = stable_identity(state)
    process = Path("/proc") / state["MainPID"]
    runner_script = "scripts/v12-v4-production-runner.ts"
    relative_script = os.fsencode(runner_script)
    absolute_script = os.fsencode(release / runner_script)
    for _ in range(40):
        gate.require(stable_identity(boot.run_state(unit)) == identity, "V4_REPAIR_TARGET_CHANGED_DURING_START")
        args = (process / "cmdline").read_bytes().split(b"\0")
        # systemd can report the launcher PID before its shell exports are carried into Node by exec.
        if args[0].rsplit(b"/", 1)[-1] == b"node" and (relative_script in args or absolute_script in args):
            gate.require((process / "cwd").resolve() == release, "V4_REPAIR_TARGET_RUNTIME_DIRECTORY_CHANGED")
            verify_running_gross_env(unit, SCOPE)
            gate.require(stable_identity(boot.run_state(unit)) == identity, "V4_REPAIR_TARGET_CHANGED_DURING_START")
            return
        time.sleep(0.25)
    raise ValueError("V4_REPAIR_TARGET_EXEC_NOT_READY")


def completed_peer_tick_during_lease(row, pid, floor, acquired_at, current, previous):
    reason = PEER_LOCK_REASONS.get(row["scope"])
    if (reason is None or previous is None or current.get("status") != "locked"
            or current.get("newOrdersAllowed") is not False or current.get("reason") != reason
            or any(type(current.get(key)) is not int or current[key] != 0 for key in COUNTERS)):
        return None
    # Market work can begin before the lease and reach the account lock later in that tick.
    waiting = boot.tick_identity_at(row, pid, floor, current)
    if waiting is None or waiting < acquired_at:
        return None
    completed = boot.verified_completed_tick(row, pid, floor, previous)
    return completed if completed is not None and completed <= acquired_at and completed < waiting else None


def quiescent(unit):
    state = boot.run_state(unit)
    return state["ActiveState"] in ("inactive", "failed") and state["MainPID"] == "0"


def read_configs(old, locations, transition=None):
    transition = transition or stopped_transition()
    config = {}
    for path_text, checksum in old["artifacts"]:
        path = Path(path_text)
        if not path.is_relative_to(SYSTEMD) or path.name in (FINAL, V4_CACHE):
            continue
        metadata, raw = read_known_file(path, 0)
        gate.require(metadata["sha256"] == checksum and metadata["gid"] == 0,
                     "V4_REPAIR_SYSTEMD_INPUT_CHANGED")
        target, content = rebase_unit_file(path, raw, transition.old_unit, transition.unit)
        config[target] = content
    broker_template = read_broker_template(transition.release / "ops/systemd/disdex-v4-rate-budget-broker@.service")
    config[SYSTEMD / transition.broker] = render_budget_broker(broker_template, transition)
    config[locations["dropin_dir"] / V4_CACHE] = render_v4_cache(transition.source)
    config[locations["dropin_dir"] / FINAL] = gate.build_dropin(
        unit=transition.unit, runner=SCOPE, source_sha=transition.source, overlay_source=locations["overlay_source"],
        base_target=locations["common"], env_file=locations["env"], gross_environment=adopted_gross_env(SCOPE),
        confirmed_bars_cache=True, staging=True, canonical_v4_margin_guard=uses_canonical_v4_margin_guard(transition.source))
    return config


class Repair:
    @property
    def transition(self):
        return getattr(self, "_transition", None) or stopped_transition()

    def __init__(self, raw, bundle_raw, *, active_predecessor=False):
        self.plan = validate_plan(raw, active=active_predecessor)
        self._transition = transition_from_plan(self.plan, active=active_predecessor)
        self.boot_raw = immutable_bytes(BOOT_PATH, 0o444)
        self.boot = boot.load_plan(BOOT_PATH)
        self.old, self.peers = split_boot(self.boot, self.transition)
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
        self.states = verify_recovery_cohort(self.boot, self.transition)
        prior = self.states[SCOPE]
        previous_ok = (active(prior) and prior["WorkingDirectory"] == str(gate.RELEASE_ROOT / self.transition.predecessor)
                       if self.transition.active_predecessor else prior["ActiveState"] == "failed" and prior["MainPID"] == "0"
                       and gate._service_property(self.transition.old_unit, "Result") == "exit-code"
                       and gate._service_property(self.transition.old_unit, "ExecMainStatus") == "2")
        gate.require(previous_ok and quiescent(self.transition.unit)
                     and not boot.sysctl("list-units", "--plain", "--no-legend", "--state=active,activating",
                                         "disdex-v12-v4-monitor@*.service"), "V4_REPAIR_UNIT_STATE_UNSAFE")
        self.hold, _, hold_hash = gate._read_hold_for_source(self.transition.source)
        gate.require(hold_hash == HOLD, "V4_REPAIR_HOLD_CHANGED")
        old_permit = gate.permit_path(SCOPE, self.transition.predecessor)
        self.predecessor = json.loads(immutable_bytes(old_permit, 0o444))
        old_marker = gate.PERMIT_ROOT / "bundles" / (self.predecessor["bundleActivationPlanSha256"] + ".active.json")
        self.authority = json.loads(immutable_bytes(old_marker, 0o444))
        gate.require(self.authority["approvalId"] == self.predecessor["approvalId"] == BUNDLE_GOAL
                     and self.authority["killSwitchSha256"] == HOLD and self.authority["active"] is True,
                     "V4_REPAIR_EXISTING_GRANT_MISMATCH")
        self.bundle = validate_bundle(bundle_raw, self.authority, self.transition)
        gate.require(self.bundle["previousBootPlanSha256"] == self.plan["bootSha256"],
                     "V4_REPAIR_BUNDLE_PREDECESSOR_CHANGED")
        member = next(row for row in self.bundle["runners"] if row["runner"] == SCOPE)
        gate.require(gate.sha256(immutable_bytes(old_permit, 0o444)) == member["previousPermitSha256"],
                     "V4_REPAIR_PREVIOUS_GRANT_MISMATCH")
        self.locations = gate._permit_locations(SCOPE, self.transition.source)
        self.units = read_configs(self.old, self.locations, self.transition)
        self.public = v4_public_paths(self.transition.source)
        self.write_paths = sorted({boot.PINS, CURRENT_PLAN, STATE, *self.public.values()})
        self.installed = {}
        self.refresh_support = {}
        self.mask = SYSTEMD / self.transition.old_unit
        self.drained = False
        self.old_broker_running = active(boot.run_state(self.transition.old_broker))
        self.masked = False
        self.committed = False
        self.snapshot = None
        self.confirm_safety(wait_for_dd=True)

    def confirm_safety(self, *, wait_for_dd=False):
        if wait_for_dd:
            # Read the signed writer's ledger during a bounded wait. Recheck
            # the live ledger and every protection before changing services.
            gate._wait_for_live_dd_observer(self.transition.source, "V4")
        gate.require(immutable_bytes(BOOT_PATH, 0o444) == self.boot_raw, "V4_REPAIR_BOOT_BASE_CHANGED")
        boot.verify_shared(self.boot)
        admission.capacity.verify_reservation_off()
        verify = verify_recovery_cohort(self.peers, self.transition)
        gate.require(all(active(state) and stable_identity(state) == stable_identity(self.states[name])
                         for name, state in verify.items()), "V4_REPAIR_PEER_RUNTIME_CHANGED")
        gate._validate_live_dd_observer(self.transition.source, "V4")
        return verify

    def confirm_release(self):
        gate._validate_candidate_source_for_readiness(self.transition.source)
        live_broker = self.transition.source in LIVE_BROKER_RELEASES
        proxy_digest = LIVE_PROXY if live_broker else PROXY
        immutable_bytes(self.transition.release / "lib/disdex-v4-rate-budget-proxy.ts", 0o444, release_digest=proxy_digest)
        immutable_bytes(self.transition.release / "deploy/v4-staged-overlay/files/lib/disdex-v4-rate-budget-proxy.ts.src",
                        0o444, release_digest=proxy_digest)
        if live_broker:
            for path, digest in LIVE_BUDGET_SOURCES.items():
                immutable_bytes(self.transition.release / path, 0o444, release_digest=digest)
        # HYPE stays pinned independently. Only reviewed V4 changes can differ
        # among the five companion source files.
        for relative in HYPE_PEER_FILES:
            metadata, before = read_known_file(gate.RELEASE_ROOT / self.transition.predecessor / relative, 0)
            gate.require(metadata and metadata["mode"] == 0o444 and metadata["gid"] in (0, 1000),
                         "V4_REPAIR_HYPE_PEER_SOURCE_UNTRUSTED")
            expected = expected_hype_companion_digest(self.transition, relative, gate.sha256(before))
            immutable_bytes(self.transition.release / relative, 0o444, release_digest=expected)
        if self.transition.source in (V4_Q102_QUOTE_WAIT, V4_H48_CERTIFICATE_RETRY, *LIVE_BROKER_RELEASES):
            immutable_bytes(self.transition.release / "lib/v12-v4-q102-held-peer-proof.ts", 0o444,
                            release_digest=QUOTE_WAIT_PROOF_DIGEST)
        gate.require(quiescent(self.transition.broker)
                     and boot.sysctl("is-enabled", self.transition.old_refresh + ".timer") == "enabled"
                     and boot.sysctl("is-active", self.transition.old_refresh + ".timer") == "active",
                     "V4_REPAIR_REFRESH_OR_BROKER_STATE_CHANGED")
        absent = {self.mask, self.transition.marker, self.locations["permit"], self.locations["env"], self.locations["overlay_source"],
                  self.locations["permit_module"], self.public["time37"], self.public["refreshLease"],
                  SYSTEMD / (self.transition.refresh + ".service"), SYSTEMD / (self.transition.refresh + ".timer")}
        self.refresh_units = refresh.refresh_units_for_release(self.transition.release)
        residue_path = SYSTEMD / (self.transition.refresh + ".service")
        self.residue = inspected_refresh_residue(residue_path, self.refresh_units[0])
        if self.residue is not None:
            absent.remove(residue_path)
        absent.update(path for path in self.units if path.name != "disdex-v12-v4@.service")
        self.refresh_support = {}
        if self.transition.source in (V4_Q102_QUOTE_WAIT, V4_H48_CERTIFICATE_RETRY, *LIVE_BROKER_RELEASES):
            retry_bytes = immutable_bytes(Path(__file__).resolve().parent / RETRY_EXECUTOR, 0o400)
            digest = gate.sha256(retry_bytes)
            gate.require(self.plan["executorsSha256"].get(RETRY_EXECUTOR) == digest,
                         "V4_REPAIR_REFRESH_RETRY_NOT_BOUND")
            retry = Path("/etc/disdex/v4-evidence-budget-retry") / digest / "retry.py"
            checksums = retry.with_name("sha256sums")
            unit, timer = self.refresh_units
            lines = unit.splitlines(keepends=True)
            starts = [line for line in lines if line.startswith(b"ExecStart=")]
            gate.require(len(starts) == 1 and starts[0].startswith(
                b"ExecStart=/usr/bin/flock -n /run/disdex-v4-evidence-refresh/refresh.lock /usr/bin/node "),
                "V4_REPAIR_REFRESH_EXECSTART_CHANGED")
            command = (f"ExecStartPre=/usr/bin/sha256sum --strict --check {checksums.as_posix()}\n"
                       "ExecStart=/usr/bin/flock -n /run/disdex-v4-evidence-refresh/refresh.lock "
                       f"/usr/bin/python3 -I -B {retry.as_posix()} %i\n").encode("ascii")
            self.refresh_units = (unit.replace(starts[0], command, 1), timer)
            self.refresh_support = refresh_retry_files_to_install({
                retry: retry_bytes, checksums: f"{digest}  {retry.as_posix()}\n".encode("ascii"),
            })
            absent.update(self.refresh_support)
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
        return gate._safe_flat_get(gate.RELEASE_ROOT / self.transition.predecessor)

    def capture(self, directory, lease):
        lease.assert_held()
        self.confirm_safety(wait_for_dd=True)
        self.confirm_release()
        flat = self.signed_flat()
        lease.assert_held()
        if self.transition.source == V4_IDLE_STALE_RECOVERY:
            if idle_review.reconcile(self, flat, directory, lease):
                emit("V4_IDLE_FALSE_OWNERSHIP_REVIEW_RECONCILED", **COUNTERS)
        gate.require(quiescent(self.transition.unit), "V4_REPAIR_TARGET_ALREADY_ACTIVE")
        if self.transition.active_predecessor:
            gate.require(stable_identity(boot.run_state(self.transition.old_unit)) == stable_identity(self.states[SCOPE]),
                         "V4_REPAIR_PREDECESSOR_CHANGED")
            self.verify_predecessor_state()
            lease.assert_held()
        elif self.transition.source in (V4_Q102_HELD_FRESHNESS, V4_Q102_QUOTE_WAIT, *LIVE_BROKER_RELEASES):
            self.verify_predecessor_state()
            lease.assert_held()
        self.drained = True
        if self.transition.active_predecessor:
            gate.systemctl("stop", self.transition.old_unit)
            lease.assert_held()
        gate.require(quiescent(self.transition.old_unit), "V4_REPAIR_PREDECESSOR_STILL_ACTIVE")
        gate.systemctl("disable", "--now", self.transition.old_refresh + ".timer")
        gate.systemctl("stop", self.transition.old_refresh + ".service")
        gate.systemctl("stop", self.transition.old_broker)
        metadata, state = read_known_file(STATE, 1000)
        lineage = json.loads(state)
        gate.require(metadata and lineage["releaseSha"] == self.transition.predecessor and lineage["schema"] == 2
                     and not lineage["state"].get("executionReview"), "V4_REPAIR_STATE_NOT_FLAT")
        snapshot = directory / "before"
        self.snapshot_digest = capture_known_files(snapshot, self.write_paths, 1000)
        self.snapshot = snapshot
        if self.residue is not None:
            residue_path = SYSTEMD / (self.transition.refresh + ".service")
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
        refresh.assert_root_mask(self.transition.old_unit)

    def verify_predecessor_state(self):
        metadata, raw = read_known_file(STATE, 1000)
        document = json.loads(raw)
        state = document["state"]
        foreign = state.get("foreign")
        if self.transition.source == V4_ENTRY_ROUNDTRIP_RECOVERY:
            gate.trusted_dir(RECONCILED_ENTRY_ARCHIVE, 0o700)
            archived, content = read_known_file(RECONCILED_ENTRY_ARCHIVE / "after-native.json", 0)
            gate.require(archived and archived["uid"] == archived["gid"] == 0 and archived["mode"] == 0o400
                         and raw == content, "V4_REPAIR_RECONCILED_ENTRY_STATE_CHANGED")
        verified_closed_peer = (self.transition.source == V4_Q102_HELD_FRESHNESS
                                and verified_q102_settlement_mark(foreign))
        if self.transition.source == V4_Q102_QUOTE_WAIT:
            verified_closed_peer = verified_quote_outage_mark(foreign, raw)
        gate.require(metadata and document["releaseSha"] == self.transition.predecessor and document["schema"] == 2
                     and state.get("executionReview") is None and (foreign == [] or verified_closed_peer)
                     and all(leg.get("status") in {"CLOSED", "CANCELLED"} for leg in state["legs"].values())
                     and all(intent.get("stage") == "TERMINAL" for intent in document["intents"].values())
                     and all(p.get("phase") == "CLOSED" for p in document["protections"].values()),
                     "V4_ACTIVE_LOCAL_EXECUTION_NOT_FLAT")

    def prepare(self, proof, v4_hashes, signed):
        gate.normalize_release_directory_permissions(self.transition.release)
        gate.normalize_release_marker_permissions(self.transition.release / ".disdex-release-sha")
        gate.normalize_common_module_permissions(self.transition.release / gate.COMMON_MODULE)
        candidate_authority_source(self.transition.source, gate.COMMON_MODULE)
        self.confirm_safety(wait_for_dd=True)
        now = gate._now_ms()
        expiry = min(self.predecessor["expiresAt"], self.authority["expiresAt"], now + 30 * 86_400_000)
        gate.require(expiry - now > 600_000, "V4_REPAIR_PRIOR_GRANT_TOO_CLOSE_TO_EXPIRY")
        self.permit = gate.build_runner_permit(
            approval_record={"id": BUNDLE_GOAL, "ordersEnabled": True}, runner=SCOPE, source_sha=self.transition.source,
            plan_sha256=self.transition.child_plan, scope=SCOPE, operation=gate.RUNNER_SPECS[SCOPE]["operation"],
            kill_switch=self.hold, kill_switch_sha256=HOLD, nonce_sha256=gate.sha256(signed["nonce"].encode("ascii")),
            issued_at=now, expires_at=expiry)
        self.permit.update(schema=gate.BUNDLE_PERMIT_SCHEMA, bundleActivationPlanSha256=self.transition.bundle)
        publish_v4_documents(proof, v4_hashes, source=self.transition.source)
        migrate_lineage(self.signed_flat, transition=self.transition)
        self.install(self.locations["permit_module"],
                     candidate_authority_source(self.transition.source, "lib/runner-order-permit.ts"))
        self.install(self.locations["overlay_source"],
                     gate.build_common_kill_switch_overlay(gate._validate_candidate_source(self.transition.source), runner=SCOPE,
                                                           permit_module_path=str(self.locations["permit_module"])))
        self.install(self.locations["env"], gate.build_env(runner=SCOPE, source_sha=self.transition.source, plan_sha256=self.transition.child_plan,
                                                           approval_id=BUNDLE_GOAL, permit=self.locations["permit"]))
        for path, raw in self.units.items():
            if path.name == "disdex-v12-v4@.service":
                gate.require(path.read_bytes() == raw, "V4_REPAIR_UNIT_TEMPLATE_CHANGED")
            else:
                self.install(path, raw)
        for path, raw in self.refresh_support.items():
            self.install(path, raw)
        for suffix, raw in zip((".service", ".timer"), self.refresh_units, strict=True):
            self.install(SYSTEMD / (self.transition.refresh + suffix), raw)
        self.pins["runners"][SCOPE].update(sha=self.transition.source, serviceUnit=self.transition.unit, releaseRoot=self.transition.release.as_posix())
        self.current["runners"][SCOPE] = self.transition.source
        restore_one(boot.PINS, gate.canonical(self.pins), self.pin_meta)
        restore_one(CURRENT_PLAN, gate.canonical(self.current), self.current_meta)
        gate.systemctl("daemon-reload")
        refresh.assert_root_mask(self.transition.old_unit)
        gate.systemctl("start", self.transition.unit)
        self.runtime = boot.run_state(self.transition.unit)
        gate.require(active(self.runtime) and self.runtime["WorkingDirectory"] == str(self.transition.release),
                     "V4_REPAIR_TARGET_NOT_RUNNING")
        verify_started_v4_environment(self.transition.unit, self.transition.release, self.runtime)
        pid = int(self.runtime["MainPID"])
        if uses_canonical_v4_margin_guard(self.transition.source):
            fields = Path(f"/proc/{pid}/environ").read_bytes().split(b"\0")
            verify_canonical_v4_margin_guard_env(self.transition.source, fields)
        live_broker = self.transition.source in LIVE_BROKER_RELEASES
        if live_broker:
            verify_live_budget_broker(self.transition)
            budget = "lib/disdex-aster-global-rate-budget.ts"
            overlay = "deploy/v4-staged-overlay/files/" + budget + ".src"
            gate.require(gate._namespace_hash(pid, self.transition.release / budget) == LIVE_BUDGET_SOURCES[overlay],
                         "V4_REPAIR_RUNTIME_BUDGET_MOUNT_MISMATCH")
        gate.require(gate._namespace_hash(pid, self.locations["common"]) ==
                     gate.sha256(self.installed[self.locations["overlay_source"]])
                     and gate._namespace_hash(pid, self.transition.release / "lib/disdex-v4-rate-budget-proxy.ts")
                     == (LIVE_PROXY if live_broker else PROXY),
                     "V4_REPAIR_RUNTIME_TRANSPORT_MISMATCH")
        gate.wait_for_aster_rate_budget_quiet()
        before = self.public["refreshCommit"].read_bytes()
        gate.systemctl("start", self.transition.refresh + ".service")
        after = self.public["refreshCommit"].read_bytes()
        commit = json.loads(after)
        gate.require(after != before and commit.get("sha") == self.transition.source and commit.get("planSha256") == self.transition.issuance
                     and commit.get("ordersEnabled") is False and commit.get("authorizesTrading") is False,
                     "V4_REPAIR_SIGNED_REFRESH_NOT_CURRENT")
        gate.systemctl("enable", "--now", self.transition.refresh + ".timer")
        self.install(self.locations["permit"], gate.canonical(self.permit))

    def warm(self, lock_fd):
        begin = boot.process_start_floor(self.runtime, gate._now_ms())
        pid = int(self.runtime["MainPID"])
        self.cycles = []
        row = {"scope": SCOPE, "sha": self.transition.source, "unit": self.transition.unit}
        self.peer_ticks = {}
        started = time.monotonic()
        progress_deadline = started + WARMUP_IDLE_SECONDS
        total_deadline = started + WARMUP_TOTAL_SECONDS
        acquire_deployment_lock(lock_fd, shared=True)
        try:
            while time.monotonic() < min(progress_deadline, total_deadline):
                peer_states = self.confirm_safety(wait_for_dd=True)
                gate.require(not self.transition.marker.exists() and not self.transition.marker.is_symlink() and quiescent(self.transition.old_unit)
                             and stable_identity(boot.run_state(self.transition.unit)) == stable_identity(self.runtime),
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
        lease.assert_held()
        self.confirm_safety(wait_for_dd=True)
        self.signed_flat()
        lease.assert_held()
        gate.require(quiescent(self.transition.old_unit) and stable_identity(boot.run_state(self.transition.unit)) == stable_identity(self.runtime),
                     "V4_REPAIR_TARGET_CHANGED")
        gate._validate_v4_live_evidence(self.transition.release, self.transition.source)
        if self.transition.source in LIVE_BROKER_RELEASES:
            verify_live_budget_broker(self.transition)
        gate.require(boot.sysctl("is-active", self.transition.refresh + ".timer") == "active", "V4_REPAIR_REFRESH_TIMER_NOT_ACTIVE")
        signature()
        members = [{key: row[key] for key in ("runner", "sourceSha", "planSha256")} for row in self.bundle["runners"]]
        marker_raw = gate.canonical({**self.authority, "runners": members, "executionPlanSha256": self.transition.bundle,
                                     "issuedAt": gate._now_ms(), "expiresAt": self.permit["expiresAt"]})
        authority_paths = expected_authorities(SCOPE, self.transition.source, self.transition.bundle)
        hashes = {path: gate.sha256(path.read_bytes()) for path in authority_paths - {self.transition.marker}}
        hashes[self.transition.marker] = gate.sha256(marker_raw)
        hashes.update({path: gate.sha256(raw) for path, raw in self.units.items() if path.name != self.transition.broker})
        successor = {**self.boot, "runners": [
            ({"scope": SCOPE, "sha": self.transition.source, "unit": self.transition.unit, "pin": [self.transition.source, self.transition.unit],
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
            lease.assert_held()
            return completed_peer_tick_during_lease(row, int(state["MainPID"]), floor, lease.acquired_at_ms,
                                                    current, self.peer_ticks.get(scope))

        try:
            gate._publish_bundle_activation(self.transition.marker, marker_raw, plan_sha256=self.transition.bundle)
            verify_runtime_permit(self.transition)
            verify_held_hype = verified_held_hype_for_transition(self.transition)
            digest = rotate_boot_plan(gate.canonical(successor), expected_previous=gate.sha256(self.boot_raw),
                                      confirm_tick=tick, verify_held_hype=verify_held_hype)
        except BaseException:
            try:
                gate.require(immutable_bytes(BOOT_PATH, 0o444) == self.boot_raw,
                             "V4_REPAIR_BOOT_COMMIT_REQUIRES_AUDIT")
                lease.assert_held()
                if self.transition.marker.exists() or self.transition.marker.is_symlink():
                    gate.require(immutable_bytes(self.transition.marker, 0o444) == marker_raw, "V4_REPAIR_MARKER_CHANGED")
                    self.transition.marker.unlink()
                    sync_directory(self.transition.marker.parent)
            except BaseException as error:
                raise RenewalUnsettled("V4_REPAIR_BOOT_COMMIT_REQUIRES_AUDIT") from error
            raise
        self.committed = True
        return digest

    def rollback(self, lease):
        gate.require(not self.committed and not self.transition.marker.exists() and not self.transition.marker.is_symlink()
                     and immutable_bytes(BOOT_PATH, 0o444) == self.boot_raw, "V4_REPAIR_ROLLBACK_REQUIRES_AUDIT")
        self.signed_flat()
        lease.assert_held()
        gate.systemctl("stop", self.transition.unit)
        if SYSTEMD / (self.transition.refresh + ".timer") in self.installed:
            gate.systemctl("disable", "--now", self.transition.refresh + ".timer")
            gate.systemctl("stop", self.transition.refresh + ".service")
        gate.systemctl("stop", self.transition.broker)
        if self.transition.active_predecessor and not quiescent(self.transition.old_unit):
            gate.systemctl("stop", self.transition.old_unit)
        gate.require(quiescent(self.transition.unit) and quiescent(self.transition.old_unit), "V4_REPAIR_ROLLBACK_UNITS_NOT_QUIESCENT")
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
                gate.systemctl("start", self.transition.old_broker)
            gate.systemctl("enable", "--now", self.transition.old_refresh + ".timer")
            if self.transition.active_predecessor:
                gate.systemctl("start", self.transition.old_unit)
                prior = boot.run_state(self.transition.old_unit)
                gate.require(active(prior) and prior["WorkingDirectory"] == str(gate.RELEASE_ROOT / self.transition.predecessor)
                             and quiescent(self.transition.unit), "V4_ACTIVE_ROLLBACK_RUNTIME_NOT_RESTORED")
        lease.assert_held()
        self.confirm_safety(wait_for_dd=True)


def migrate_lineage(signed_flat, *, transition=None):
    transition = transition or stopped_transition()
    """Retry only a proven pre-write contention while V4 is quiescent."""
    original = read_known_file(STATE, 1000)
    for attempt in range(4):
        gate.require(quiescent(transition.old_unit) and quiescent(transition.unit) and read_known_file(STATE, 1000) == original,
                     "V4_REPAIR_LINEAGE_STATE_CHANGED")
        venue = signed_flat()
        try:
            return gate._migrate_v4_execution_lineage_if_needed(source_sha=transition.source, venue=venue)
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


def verify_runtime_permit(transition=None):
    transition = transition or stopped_transition()
    tsx = gate._validate_tsx_runtime_for_release(release=transition.release, tsx=transition.release / "node_modules/.bin/tsx")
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
                             "-e", script, transition.source, transition.child_plan, BUNDLE_GOAL],
                            cwd=transition.release, env={"PATH": "/usr/bin:/bin"}, text=True,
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
    active_predecessor = mode in ("preflight-active", "execute-active")
    if active_predecessor:
        mode = mode.removesuffix("-active")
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
        repair = Repair(raw, immutable_bytes(stage / "bundle-plan.json", 0o400), active_predecessor=active_predecessor)
        transition = repair.transition
        repair.confirm_release()
        hashes = admission.verify_v4(identifier, repair.bundle, transition.bundle, gate._now_ms(),
                                     control=transition.issuance_control, plan=transition.issuance, source=transition.source)
        proof = admission.packet_directory(admission.V4_PROOFS, transition.source + "-" + identifier)
        flat = repair.signed_flat()
        if active_predecessor or transition.source in LIVE_BROKER_RELEASES:
            repair.verify_predecessor_state()
        if active_predecessor:
            if transition.source not in (V4_Q102_HELD_FRESHNESS, V4_Q102_QUOTE_WAIT, V4_ENTRY_ROUNDTRIP_RECOVERY):
                incumbent = replace(transition, source=transition.predecessor,
                                    child_plan=repair.predecessor["planSha256"])
                verify_runtime_permit(incumbent)
            else:
                # A stopped predecessor cannot refresh an expired lease. Its
                # existing order permit and the new candidate TIME37 artifacts
                # were checked separately above.
                repair.confirm_safety()
        if mode == "preflight":
            if transition.source == V4_IDLE_STALE_RECOVERY:
                idle_review.verified_review(repair, flat)
            emit("V4_REPAIR_PREFLIGHT_PASS", sourceSha=transition.source, ordersEnabled=False, **COUNTERS)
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
            emit("V4_REPAIR_READY_FOR_FRESH_SIGNATURE", sourceSha=transition.source, cycles=repair.cycles)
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
                # Close the verified rollback lease before writing to the
                # SSH channel, which may have disconnected during warmup.
                try:
                    emit("V4_REPAIR_ROLLED_BACK", sourceSha=transition.predecessor, **COUNTERS)
                except BrokenPipeError:
                    pass
            raise
        emit("V4_REPAIR_COMMITTED", sourceSha=transition.source, cycles=repair.cycles, pid=int(repair.runtime["MainPID"]),
             bootSha256=digest, holdSha256=HOLD, ordersEnabled=True, **COUNTERS)


if __name__ == "__main__":
    try:
        main()
    except (OSError, ValueError, RuntimeError, TypeError, KeyError, subprocess.SubprocessError) as exc:
        reason, _, scope = str(exc).partition(":")
        if reason in ("BOOT_PLAN_RUNTIME_TICK_MISSING", "ORDER_AUTHORITY_NOT_CURRENT",
                      "V4_REPAIR_PEER_ORDER_AUTHORITY_NOT_CURRENT") and scope in boot.TAGS:
            reason += "_" + scope
        sys.exit(reason if re.fullmatch(r"[A-Z][A-Z0-9_]{3,125}", reason) else "V4_REPAIR_ROOT_BLOCKED_" + type(exc).__name__.upper())
