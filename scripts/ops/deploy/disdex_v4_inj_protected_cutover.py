"""Digest-bound replacement of two V4 modules with the existing INJ STOP in place."""
import hashlib
import json
import os
from datetime import datetime
from decimal import Decimal
from pathlib import Path
import re
import signal
import subprocess
import sys
import time

import disdex_runner_scoped_order_enable as gate
import disdex_stable4_pinned_boot_restore as boot
from disdex_aster_capacity_account_lease import account_lease
from disdex_aster_capacity_config_packet import immutable_bytes
from disdex_aster_capacity_recovery_files import capture_known_files, read_known_file, restore_known_files, restore_one
from disdex_aster_capacity_joint_approval import BUNDLE_GOAL
from disdex_owner_approval import acquire_deployment_lock
from disdex_v4_budget_repair_live import (
    COUNTERS, active, authorize, emit, interrupted, quiescent, read_token, stable_identity,
)

SOURCE = "24d3bd0ccc739e02a01a1e9c1794aed7f77c1572"
SCOPE = "V12_V4"
UNIT = f"disdex-v12-v4@{SOURCE}.service"
BROKER = f"disdex-v4-rate-budget-broker@{SOURCE}.service"
REFRESH_UNIT = f"disdex-v4-dynamic-evidence-refresh@{SOURCE}.service"
REFRESH = REFRESH_UNIT.removesuffix(".service") + ".timer"
RELEASE = gate.RELEASE_ROOT / SOURCE
FILES = ("lib/v12-v4-runner-engine.ts", "lib/v12-v4-order-cycle.ts")
BOOT = boot.INSTALL / "plan.json"
STATE = Path("/var/lib/disdex/v12-v4/orders.json")
DROPIN = Path("/etc/systemd/system") / (UNIT + ".d") / "zzzzzzzzzzzz-inj-entry-reconciliation.conf"
REFRESH_FRAGMENT = Path("/etc/systemd/system") / REFRESH_UNIT
REFRESH_DROPIN = REFRESH_FRAGMENT.with_name(REFRESH_UNIT + ".d") / "zz-inj-release-bound-evidence.conf"
COLLECTOR = RELEASE / "scripts/ops/root/disdex-v4-dynamic-evidence-refresh.ts"
CERTIFICATE = Path("/etc/disdex/v12-v4-production-certification.json")
REFRESH_LEASE = boot.OPS / "refresh-leases" / "v4" / (SOURCE + ".json")
PENDING_EXPOSURE = Path("/var/lib/disdex/shared/pending-exposure.json")
PENDING_MAINTENANCE = boot.OPS / "pending-maintenance"
PENDING_MAINTENANCE_RECEIPT = PENDING_MAINTENANCE / "committed/e6afd90883544bbe9d3a6bf9e13614fa9737c65a.json"
PENDING_FRESHNESS_MS = 15 * 60_000
STOP_TIMEOUT_SECONDS = 70
REFRESH_TIMEOUT_SECONDS = 130
REFRESH_LEASE_LIFETIME_SECONDS = 86_400
STATIC_EVIDENCE = {
    "routeSourceParity": Path("/etc/disdex/v12-v4-evidence/route-source-parity.json"),
    "v4ExecutionTests": Path("/etc/disdex/v12-v4-evidence/v4-execution-tests.json"),
}
REFRESH_OLD_CHECK = b"validateV4SharedExecutionEvidencePayloads(payloads, sha, now, false, input.scopedHold);"
REFRESH_SCOPED_CHECK = b"validateV4SharedExecutionEvidencePayloads(payloads, sha, now, input.scopedHold !== undefined, input.scopedHold);"
OPS = boot.OPS / "v4-inj-protected-cutover"
ARTIFACTS = Path("/etc/disdex/v4-inj-protected-cutover")
READY = "V4_INJ_CUTOVER_READY_FOR_SIGNATURE"
DONE = "V4_INJ_CUTOVER_LIVE_VERIFIED"
ROLLED_BACK = "V4_INJ_CUTOVER_ROLLED_BACK"
LEASE_REISSUED = "V4_INJ_EVIDENCE_LEASE_REISSUED"
PENDING_REFRESHED = "V4_INJ_PROTECTED_PENDING_REFRESHED"


SIGNED_PROBE = r"""
import { AsterV3Client } from "./lib/aster-v3-client.ts";
const readOnly = (input, init) => {
  const url = new URL(String(input));
  if (init?.method !== "GET" || init.body || url.origin !== "https://fapi.asterdex.com" ||
      !/^\/fapi\/v3\/(positionRisk|openOrders)$/.test(url.pathname) ||
      !url.searchParams.has("signature")) throw Error("V4_INJ_GET_ONLY");
  return fetch(input, {...init, redirect:"error"});
};
async function main() {
  const client = new AsterV3Client({
    baseUrl:process.env.ASTER_FUTURES_BASE_URL, userAddress:process.env.ASTER_USER_ADDRESS,
    privateKey:process.env.ASTER_API_PRIVATE_KEY, fetchImpl:readOnly,
    requestTimeoutMs:10000, readOnlyRateLimitMaxRetries:0,
  });
  if (!client.hasTradingCredentials()) throw Error("V4_INJ_SIGNED_GET_UNAVAILABLE");
  async function get(run) {
    for (let retry=0; ; retry++) {
      try { return await run(); }
      catch (error) {
        const wait = /^ASTER_GLOBAL_RATE_BUDGET_SATURATED:([0-9]{1,4})$/.exec(error?.message);
        if (!wait || retry === 3 || +wait[1] > 8000) throw error;
        await new Promise(resolve => setTimeout(resolve, +wait[1] + 600));
      }
    }
  }
  const orders=await get(()=>client.getOpenOrders());
  const positions=await get(()=>client.getPositions());
  if (positions.some(row=>typeof row.positionAmt!=="string"||!row.positionAmt.trim()||
      !Number.isFinite(Number(row.positionAmt)))) throw Error("V4_INJ_SIGNED_POSITION_INVALID");
  console.log(JSON.stringify({orders, positions:positions.filter(row=>Number(row.positionAmt)!==0), observedAt:Date.now()}));
}
main().catch(() => {process.exitCode=1;});
"""

AUTHORITY_PROBE = r"""
import { readV4TimeStopApproval } from "./lib/v12-v4-time-stop-approval.ts";
import { assertV4CertifiedOrder } from "./lib/v12-v4-certified-gates.ts";
const sha=process.argv[1];
async function main() {
  await readV4TimeStopApproval(sha);
  // Validates the current certificate, scoped permit and HOLD binding. No adapter is constructed.
  await assertV4CertifiedOrder(sha, {legId:"read-only-authorization-proof",action:"ENTRY",
    sequence:0,symbol:"INJUSDT",positionSide:"LONG",quantity:1,price:1,signalTs:Date.now()});
  console.log("V4_INJ_SCOPED_AUTHORITY_VERIFIED");
}
main().catch(error=>{
  const reason=String(error?.message ?? "").split(":", 1)[0];
  if (/^(?:V4|RUNNER_ORDER_PERMIT)_[A-Z0-9_]{1,72}$/.test(reason)) console.error(reason);
  process.exitCode=1;
});
"""

PREDECESSOR_PERMIT_PROBE = r"""
import { readFile } from "node:fs/promises";
import { readRunnerOrderPermit } from "./lib/runner-order-permit.ts";
import { assertV4ScopedHoldPermit, validateV4ScopedHoldBinding } from "./lib/v12-v4-scoped-hold-evidence.ts";
import { readV4TimeStopApproval } from "./lib/v12-v4-time-stop-approval.ts";
async function main() {
  const [sha, approvalId, path] = process.argv.slice(1);
  const cert = JSON.parse(await readFile(path, "utf8"));
  const hold = validateV4ScopedHoldBinding(cert.scopedHold);
  const permit = await readRunnerOrderPermit({runtimeSha:sha, runner:"V12_V4", scope:"V12_V4",
    operation:"V12_V4_SCOPED_ORDER_ENABLE", planSha256:hold.runnerPlanSha256, approvalId});
  assertV4ScopedHoldPermit(permit, hold);
  await readV4TimeStopApproval(sha);
  console.log("V4_INJ_PREDECESSOR_PERMIT_VERIFIED");
}
main().catch(()=>{process.exitCode=1;});
"""


def read_inventory():
    command = (
        'set -ae; for f in /etc/disdex/disdex-v13d-v11eq-v96.env '
        '/etc/disdex/disdex-v12-pengu-v2-v52.env /etc/disdex/disdex-v12-v4.env; do . "$f"; done; set +a; '
        'export DISDEX_ACCOUNT_LOCK_PATH=/var/lib/disdex/shared/account-order.lock '
        'DISDEX_ASTER_GLOBAL_RATE_BUDGET_PATH=/var/lib/disdex/shared/aster-rate-budget.json; '
        'exec /usr/bin/node node_modules/tsx/dist/cli.mjs -e "$1"'
    )
    gate.wait_for_aster_rate_budget_quiet()
    result = subprocess.run(["/bin/bash", "-c", command, "v4-inj-witness", SIGNED_PROBE],
                            cwd=RELEASE, capture_output=True, text=True, timeout=70)
    gate.require(result.returncode == 0, "V4_INJ_SIGNED_INVENTORY_UNAVAILABLE")
    observed = json.loads(result.stdout)
    gate.require(type(observed["observedAt"]) is int and 0 <= boot.now() - observed["observedAt"] <= 30_000,
                 "V4_INJ_SIGNED_INVENTORY_STALE")
    return observed


def exact_one(rows, reason):
    gate.require(len(rows) == 1, reason)
    return rows[0]


def verify_owned_stop(ledger, venue, expected, *, exclusive):
    gate.require(ledger["schema"] == 2 and ledger["releaseSha"] == SOURCE
                 and not ledger["state"].get("executionReview"), "V4_INJ_LEDGER_UNTRUSTED")
    opened = [leg for leg in ledger["state"]["legs"].values() if leg["qty"] > 0]
    leg = exact_one([row for row in opened if row["candidate"]["symbol"] == "INJUSDT"], "V4_INJ_LEG_CHANGED")
    protection = ledger["protections"][leg["id"]]
    stop_id = protection["stopClientOrderId"]
    intent = ledger["intents"][stop_id]
    quantity, price = Decimal("3.5"), Decimal(expected["stopPrice"])
    gate.require(
        leg["id"] == expected["legId"] and leg["status"] == "OPEN" and leg.get("plannedExit") is None
        and leg["candidate"]["effectiveSide"] == "LONG" and Decimal(str(leg["qty"])) == quantity
        and abs(Decimal(str(leg["entryNotional"])) - quantity * Decimal(expected["entryPrice"])) <= Decimal("1e-10")
        and protection["phase"] == "STOP_CONFIRMED" and Decimal(str(protection["protectedQty"])) == quantity
        and gate.sha256(stop_id.encode()) == expected["stopIdSha256"]
        and intent["action"] == "STOP" and intent["legId"] == leg["id"] and intent["stage"] == "ACKNOWLEDGED"
        and intent["clientOrderId"] == stop_id
        and gate.sha256(str(intent["venueOrderId"]).encode()) == expected["venueIdSha256"]
        and abs(Decimal(str(intent["command"]["price"])) - price) <= Decimal("1e-10")
        and Decimal(str(intent["command"]["quantity"])) == quantity,
        "V4_INJ_LEDGER_STOP_CHANGED",
    )
    positions, orders = venue["positions"], venue["orders"]
    position = exact_one([row for row in positions if row["symbol"] == "INJUSDT"], "V4_INJ_VENUE_POSITION_CHANGED")
    order = exact_one([row for row in orders if row["symbol"] == "INJUSDT"], "V4_INJ_VENUE_STOP_CHANGED")
    gate.require(
        position["positionSide"] == "BOTH" and Decimal(str(position["positionAmt"])) == quantity
        and Decimal(str(position["entryPrice"])) == Decimal(expected["entryPrice"])
        and order["clientOrderId"] == stop_id and str(order["orderId"]) == str(intent["venueOrderId"])
        and (order["side"], order["status"], order["type"], order["workingType"]) == ("SELL", "NEW", "STOP_MARKET", "MARK_PRICE")
        and order["reduceOnly"] is True and order.get("closePosition") is not True
        and Decimal(str(order["origQty"])) == quantity and Decimal(str(order["executedQty"])) == 0
        and Decimal(str(order["stopPrice"])) == price,
        "V4_INJ_VENUE_STOP_CHANGED",
    )
    if exclusive:
        unsettled = [row for row in ledger["intents"].values() if row["stage"] != "TERMINAL"]
        gate.require(len(opened) == len(positions) == len(orders) == 1
                     and unsettled == [intent] and not ledger["state"]["foreign"], "V4_INJ_UNEXPECTED_EXPOSURE")


def verify_inventory(plan, lease, *, exclusive):
    lease.assert_held()
    before, raw = read_known_file(STATE, 1000)
    inventory = read_inventory()
    if "settledStop" in plan:
        verify_settled_stop(json.loads(raw), inventory, plan["position"])
    else:
        verify_owned_stop(json.loads(raw), inventory, plan["position"], exclusive=exclusive)
    lease.assert_held()
    gate.require(read_known_file(STATE, 1000)[0] == before, "V4_INJ_LEDGER_CHANGED_DURING_SIGNED_READ")
    boot.verify_shared(boot.load_plan(BOOT))
    return before["sha256"], inventory["observedAt"]


def verify_settled_stop(ledger, venue, expected):
    state = ledger["state"]
    leg_id = expected["legId"]
    leg = state["legs"][leg_id]
    protection = ledger["protections"][leg_id]
    owned = exact_one(
        [intent for cid, intent in ledger["intents"].items()
         if gate.sha256(cid.encode()) == expected["stopIdSha256"]],
        "V4_INJ_SETTLED_INTENT_NOT_UNIQUE",
    )
    fills = [event for event in state["journal"] if event["type"] == "EXIT_FILL" and event.get("id") == leg_id]
    gate.require(
        ledger["schema"] == 2 and ledger["releaseSha"] == SOURCE and not state.get("executionReview")
        and not state["foreign"] and not venue["positions"] and not venue["orders"]
        and all(row["qty"] == 0 and row["status"] in ("CLOSED", "CANCELLED") for row in state["legs"].values())
        and all(row["stage"] == "TERMINAL" for row in ledger["intents"].values())
        and all(row["phase"] == "CLOSED" for row in ledger["protections"].values())
        and leg["status"] == "CLOSED" and protection["protectedQty"] == 0
        and owned["legId"] == leg_id and owned["action"] == "STOP" and owned["stage"] == "TERMINAL"
        and gate.sha256(owned["venueOrderId"].encode()) == expected["venueIdSha256"]
        and all(event["eventId"].startswith("venue-exit:INJUSDT:") for event in fills)
        and sum(Decimal(str(event["qty"])) for event in fills) == Decimal("3.5")
        and any(event["type"] == "EXIT_REQUEST" and event.get("id") == leg_id
                and event["eventId"] == "venue-protection-close:" + owned["clientOrderId"]
                for event in state["journal"]),
        "V4_INJ_SETTLED_LEDGER_OR_INVENTORY_CHANGED",
    )


def scopes(config):
    states = boot.inspect_units(config)
    gate.require(states[SCOPE]["OrderPermitCurrent"], "V4_INJ_SCOPED_PERMIT_NOT_CURRENT")
    peers = {name: stable_identity(state) for name, state in states.items() if name != SCOPE}
    gate.require(all(active(state) for name, state in states.items() if name != SCOPE), "V4_INJ_PEER_NOT_ACTIVE")
    return states[SCOPE], peers


def service(command):
    subprocess.run(["/usr/bin/systemctl", command, UNIT], check=True, capture_output=True,
                   timeout=STOP_TIMEOUT_SECONDS)


def verified_mount(pid, digests):
    root = Path("/proc") / str(pid) / "root"
    for name, expected in digests.items():
        path = root / RELEASE.relative_to("/") / name
        gate.require(gate.sha256(path.read_bytes()) == expected, "V4_INJ_RUNTIME_BYTES_CHANGED")


def verify_stopped_predecessor(config, digests):
    row = exact_one([runner for runner in config["runners"] if runner["scope"] == SCOPE],
                    "V4_INJ_PREDECESSOR_PIN_MISSING")
    artifacts = dict(row["artifacts"])
    sources = {RELEASE / name: RELEASE / name for name in digests}
    mounted = set()
    for prop in ("BindPaths", "BindReadOnlyPaths"):
        for entry in boot.sysctl("show", UNIT, "--property=" + prop, "--value").split():
            fields = entry.split(":", 2)
            source, target = Path(fields[0]), Path(fields[1] if len(fields) > 1 else fields[0])
            gate.require(not any(target in path.parents for path in sources), "V4_INJ_PREDECESSOR_PARENT_BIND")
            if target in sources:
                gate.require(prop == "BindReadOnlyPaths" and target not in mounted
                             and len(fields) == 3 and fields[2] in ("bind", "rbind")
                             and artifacts.get(source.as_posix()) == digests[target.relative_to(RELEASE).as_posix()],
                             "V4_INJ_PREDECESSOR_BIND_UNVERIFIED")
                sources[target] = source
                mounted.add(target)
    for target, source in sources.items():
        metadata, _ = read_known_file(source, 0)
        gate.require(metadata is not None and not metadata["mode"] & 0o222
                     and metadata["sha256"] == digests[target.relative_to(RELEASE).as_posix()],
                     "V4_INJ_PREDECESSOR_BYTES_CHANGED")


def verify_authority(pid):
    env = (Path("/proc") / str(pid) / "environ").read_bytes().split(b"\0")
    for required in (b"V12_V4_OPERATION_MODE=CERTIFIED", b"V12_V4_EXECUTION_STORE_PATH=" + os.fsencode(STATE),
                     b"DISDEX_RUNNER_ORDER_APPROVAL_ID=" + BUNDLE_GOAL.encode()):
        gate.require(required in env, "V4_INJ_EFFECTIVE_LIVE_MODE_CHANGED")
    result = subprocess.run(
        ["/usr/bin/nsenter", "--target", str(pid), "--mount", "--",
         "/bin/bash", "-c", 'cd "$1" && shift && exec "$@"', "v4-inj-authority", str(RELEASE),
         "/usr/sbin/runuser", "-u", "deploy", "--", "/usr/bin/node", str(RELEASE / "node_modules/tsx/dist/cli.mjs"),
         "-e", AUTHORITY_PROBE, SOURCE],
        env={"PATH": "/usr/bin:/bin", "DISDEX_RUNNER_ORDER_APPROVAL_ID": BUNDLE_GOAL},
        cwd=RELEASE, capture_output=True, text=True, timeout=25,
    )
    reason = result.stderr.strip()
    if result.returncode and re.fullmatch(r"(?:V4|RUNNER_ORDER_PERMIT)_[A-Z0-9_]{1,72}", reason):
        raise RuntimeError(reason)
    gate.require(result.returncode == 0 and result.stdout.strip() == "V4_INJ_SCOPED_AUTHORITY_VERIFIED",
                 "V4_INJ_SCOPED_AUTHORITY_PROBE_FAILED")


def render(config, payload, artifact_dir):
    targets = {artifact_dir / (Path(name).name + ".src"): RELEASE / name for name in FILES}
    files = {path: payload[target.relative_to(RELEASE).as_posix()] for path, target in targets.items()}
    sums = artifact_dir / "sha256sums"
    files[sums] = "".join(f"{gate.sha256(raw)}  {path}\n" for path, raw in files.items()).encode()
    mounts = "".join(f"BindReadOnlyPaths={path}:{target}\n" for path, target in targets.items())
    dropin = f"[Service]\n{mounts}ExecStartPre=/usr/bin/sha256sum --strict --check {sums}\n".encode()
    files[DROPIN] = dropin
    row = next(row for row in config["runners"] if row["scope"] == SCOPE)
    gate.require(DROPIN.as_posix() not in dict(row["artifacts"]), "V4_INJ_PROJECTION_ALREADY_PRESENT")
    row["artifacts"] += [[str(path), gate.sha256(raw)] for path, raw in files.items()]
    return dropin, {path: raw for path, raw in files.items() if path != DROPIN}


def install_or_verify_artifacts(directory, expected):
    gate.require(all(path.parent == directory for path in expected), "V4_INJ_ARTIFACT_PATH_CHANGED")
    directory.mkdir(mode=0o755, exist_ok=True)
    gate.trusted_dir(directory, 0o755)
    present = set(directory.iterdir())
    gate.require(present <= set(expected), "V4_INJ_ARTIFACT_SET_CHANGED")
    for path in present:
        raw = expected[path]
        metadata, observed = read_known_file(path, 0)
        gate.require(metadata == {"sha256": gate.sha256(raw), "mode": 0o444, "uid": 0, "gid": 0}
                     and observed == raw, "V4_INJ_EXISTING_ARTIFACT_CHANGED")
    for path, raw in expected.items():
        if path not in present:
            gate.install_exact(path, raw)


def fixed_collector(raw):
    # The v5 certificate already treats only the two release-bound proofs as static.
    # Live and legacy proofs retain their timestamp checks in the shared validator.
    gate.require(raw.count(REFRESH_OLD_CHECK) == 1, "V4_INJ_COLLECTOR_SOURCE_CHANGED")
    return raw.replace(REFRESH_OLD_CHECK, REFRESH_SCOPED_CHECK, 1)


def prepare_refresh(plan, artifact_dir):
    refresh = plan["evidenceRefresh"]
    state = boot.run_state(REFRESH_UNIT)
    gate.require(state["FragmentPath"] == str(REFRESH_FRAGMENT) and not state["DropInPaths"]
                 and state["NeedDaemonReload"] == "no", "V4_INJ_REFRESH_BASELINE_CHANGED")
    for path, key in ((REFRESH_FRAGMENT, "unitSha256"), (CERTIFICATE, "certificateSha256"),
                      (COLLECTOR, "originalCollectorSha256")):
        gate.require(read_known_file(path, 0)[0]["sha256"] == refresh[key], "V4_INJ_REFRESH_BASELINE_CHANGED")
    cert = json.loads(read_known_file(CERTIFICATE, 0)[1])
    gate.require(cert["schema"] == "disdex-v12-v4-production-certification/v5" and cert["approvedSha"] == SOURCE
                 and cert["scopedHold"]["killSwitchSha256"] == plan["holdSha256"], "V4_INJ_REFRESH_CERTIFICATE_CHANGED")
    for key, path in STATIC_EVIDENCE.items():
        gate.require(read_known_file(path, 0)[0]["sha256"] == cert["evidenceSha256"][key], "V4_INJ_STATIC_EVIDENCE_CHANGED")
    raw = fixed_collector(read_known_file(COLLECTOR, 0)[1])
    gate.require(gate.sha256(raw) == refresh["fixedCollectorSha256"], "V4_INJ_COLLECTOR_HASH_MISMATCH")
    path = artifact_dir / "dynamic-evidence-refresh.ts.src"
    sums = artifact_dir / "evidence-refresh.sha256sums"
    dropin = (f"[Service]\nBindReadOnlyPaths={path}:{COLLECTOR}\n"
              f"ExecStartPre=/usr/bin/sha256sum --strict --check {sums}\n").encode()
    return dropin, {path: raw, sums: f"{gate.sha256(raw)}  {path}\n".encode()}


def refresh_evidence():
    result = subprocess.run(["/usr/bin/systemctl", "start", REFRESH_UNIT], capture_output=True,
                            timeout=REFRESH_TIMEOUT_SECONDS)
    gate.require(result.returncode == 0, "V4_INJ_EVIDENCE_REFRESH_UNIT_FAILED")
    gate._validate_v4_live_evidence(RELEASE, SOURCE)


def read_refresh_lease(hold_digest):
    meta, raw = read_known_file(REFRESH_LEASE, 0)
    gate.require(meta is not None and meta["gid"] == 0 and meta["mode"] == 0o600,
                 "V4_INJ_EVIDENCE_LEASE_UNTRUSTED")
    lease = json.loads(raw)
    gate.require(lease["schema"] == "disdex-v4-evidence-refresh-lease/v2"
                 and lease["approvedSha"] == SOURCE and lease["approvedRunner"] == SCOPE
                 and lease["approvedRunners"] == [SCOPE] and lease["approvedShaByRunner"] == {SCOPE: SOURCE}
                 and lease["scope"] == "V4_EVIDENCE_REFRESH_ONLY" and lease["ordersEnabled"] is False
                 and lease["signatureVerified"] is True and lease["authorizationMethod"] == "OWNER_SIGNED_TOKEN"
                 and lease["route"] == "GITHUB_ACTIONS"
                 and lease.get("scopedHold", {}).get("killSwitchSha256") == hold_digest,
                 "V4_INJ_EVIDENCE_LEASE_IDENTITY_MISMATCH")
    return (meta, raw), lease


def require_refresh_lease(hold_digest, now_ms):
    _, lease = read_refresh_lease(hold_digest)
    approved_at, expires_at = lease["approvedAt"], lease["expiresAt"]
    gate.require(type(approved_at) is int and type(expires_at) is int
                 and 0 < approved_at * 1000 <= now_ms
                 and expires_at * 1000 > now_ms + (STOP_TIMEOUT_SECONDS + REFRESH_TIMEOUT_SECONDS) * 1000,
                 "V4_INJ_EVIDENCE_LEASE_EXPIRED_OR_TOO_CLOSE")


def reissued_lease(previous, signature, plan_digest, now_ms, certificate_until):
    now = now_ms // 1000
    old_start, old_end = previous["approvedAt"], previous["expiresAt"]
    gate.require(type(old_start) is int and type(old_end) is int and 0 < old_start < old_end <= now,
                 "V4_INJ_EVIDENCE_REISSUE_REQUIRES_EXPIRED_LEASE")
    gate.require(signature.get("ordersEnabled") is False, "V4_INJ_EVIDENCE_REISSUE_ORDER_AUTHORITY")
    nonce_digest = gate.sha256(signature["nonce"].encode("ascii"))
    gate.require(nonce_digest != previous["approvalNonceDigest"], "V4_INJ_EVIDENCE_REISSUE_NONCE_REUSED")
    end = min(now + REFRESH_LEASE_LIFETIME_SECONDS, certificate_until)
    gate.require(end > now + STOP_TIMEOUT_SECONDS + REFRESH_TIMEOUT_SECONDS,
                 "V4_INJ_EVIDENCE_REISSUE_CERTIFICATE_WINDOW")
    return {**previous, "approvedAt": now, "expiresAt": end, "planSha256": plan_digest,
            "approvalNonceDigest": nonce_digest, "leaseId": nonce_digest[:32],
            "approvalIssuedAt": signature["issuedAt"], "approvalExpiresAt": signature["expiresAt"]}


def read_reissue_predecessor(plan):
    original, previous = read_refresh_lease(plan["holdSha256"])
    gate.require(original[0]["sha256"] == plan["refreshLeaseBeforeSha256"]
                 and type(previous.get("expiresAt")) is int and previous["expiresAt"] * 1000 <= boot.now(),
                 "V4_INJ_EVIDENCE_REISSUE_PREDECESSOR_CHANGED")
    cert_meta, raw_cert = read_known_file(CERTIFICATE, 0)
    gate.require(cert_meta is not None and cert_meta["sha256"] == plan["evidenceRefresh"]["certificateSha256"],
                 "V4_INJ_REFRESH_CERTIFICATE_CHANGED")
    cert = json.loads(raw_cert)
    gate.require(cert["schema"] == "disdex-v12-v4-production-certification/v5" and cert["approvedSha"] == SOURCE
                 and cert["scopedHold"] == previous["scopedHold"], "V4_INJ_REFRESH_CERTIFICATE_CHANGED")
    pending_meta, _, pending = read_pending_snapshot()
    require_reissue_reservation_snapshot(pending, plan["releasedReservationsSha256"], boot.now())
    until = int(datetime.fromisoformat(cert["validUntil"].replace("Z", "+00:00")).timestamp())
    gate.require(until * 1000 > boot.now() + (STOP_TIMEOUT_SECONDS + REFRESH_TIMEOUT_SECONDS) * 1000,
                 "V4_INJ_EVIDENCE_REISSUE_CERTIFICATE_WINDOW")
    return original, previous, until, pending_meta["sha256"]


def require_reissue_reservation_snapshot(pending, expected, now):
    # The regular reservation refresh requires an active V4 owner for held
    # exposure. This no-order reissue instead requires a frozen RELEASED-only
    # snapshot and two fresh, signed reads of the identical position and STOP.
    gate.require(pending["schema"] == "disdex-pending-exposure/v1"
                 and pending["accountScope"] == "ASTER_FUTURES" and type(pending["updatedAt"]) is int
                 and 0 < pending["updatedAt"] <= now and isinstance(pending["entries"], list)
                 and all(row["status"] == "RELEASED" for row in pending["entries"]),
                 "V4_INJ_EVIDENCE_REISSUE_PENDING_EXPOSURE")
    contents = {key: pending[key] for key in ("schema", "accountScope", "entries")}
    gate.require(gate.sha256(gate.canonical(contents)) == expected,
                 "V4_INJ_EVIDENCE_REISSUE_RESERVATIONS_CHANGED")


def read_pending_snapshot():
    meta, raw = read_known_file(PENDING_EXPOSURE, 1000)
    gate.require(meta is not None and meta["uid"] == meta["gid"] == 1000 and meta["mode"] == 0o600,
                 "V4_INJ_PENDING_REGISTRY_UNTRUSTED")
    return meta, raw, json.loads(raw)


def require_fresh_pending():
    _, _, pending = read_pending_snapshot()
    stamp = pending.get("updatedAt")
    gate.require(pending.get("schema") == "disdex-pending-exposure/v1"
                 and pending.get("accountScope") == "ASTER_FUTURES"
                 and type(stamp) is int and stamp > 0 and 0 <= boot.now() - stamp <= PENDING_FRESHNESS_MS
                 and isinstance(pending.get("entries"), list)
                 and all(row.get("status") == "RELEASED" for row in pending["entries"]),
                 "V4_INJ_PENDING_PROOF_NOT_FRESH")


def protected_pending_baseline(plan):
    require_refresh_lease(plan["holdSha256"], boot.now())
    revoked = PENDING_MAINTENANCE / "revoked"
    gate.require(not revoked.exists() and not revoked.is_symlink(), "V4_INJ_PENDING_MAINTENANCE_REVOKED")
    boot.trusted(PENDING_MAINTENANCE_RECEIPT)
    raw = PENDING_MAINTENANCE_RECEIPT.read_bytes()
    gate.require(gate.sha256(raw) == plan["pendingMaintenanceReceiptSha256"],
                 "V4_INJ_PENDING_MAINTENANCE_CHANGED")
    receipt = json.loads(raw)
    gate.require(receipt["schema"] == "disdex-pending-maintenance-receipt/v1"
                 and receipt["scope"] == "PENDING_RECONCILE_ONLY"
                 and receipt["status"] == "COMMITTED_NO_ORDER_MAINTENANCE"
                 and receipt["ordersEnabled"] is False and receipt["authorizesTrading"] is False
                 and receipt["allowedMutations"] == ["pending-exposure.updatedAt"]
                 and receipt["preserveEntries"] is True, "V4_INJ_PENDING_MAINTENANCE_SCOPE_INVALID")
    baseline = read_pending_snapshot()
    require_reissue_reservation_snapshot(baseline[2], plan["releasedReservationsSha256"], boot.now())
    gate.require(baseline[0]["sha256"] == plan["pendingBeforeSha256"], "V4_INJ_PENDING_PREDECESSOR_CHANGED")
    return baseline


def refreshed_reservations(original, proof_time, now):
    gate.require(type(proof_time) is int and original["updatedAt"] < proof_time <= now
                 and now - proof_time <= 30_000, "V4_INJ_PENDING_SIGNED_OBSERVATION_STALE")
    return gate.canonical({**original, "updatedAt": proof_time})


def refresh_protected_pending(plan, bundle, candidate, run, ci, campaign):
    config = boot.load_plan(BOOT)
    boot.verify_shared(config)
    before, peers = scopes(config)
    gate.require(quiescent(UNIT) and before["NRestarts"] == "0", "V4_INJ_PENDING_REQUIRES_STOPPED_V4")
    verify_stopped_predecessor(config, {**plan["baseSha256"], **plan["preservedSha256"]})
    verify_runtime_permit()
    gate._wait_for_live_dd_observer(SOURCE, "V4")
    with account_lease(SOURCE, run) as lease:
        try:
            meta, prior, registry = protected_pending_baseline(plan)
            first_ledger, first_time = verify_inventory(plan, lease, exclusive=True)
            emit(READY, sourceSha=SOURCE)
            authorize(read_token(), candidate, run, ci, campaign, gate.sha256(bundle), consume=True,
                      orders_enabled=False)
            second_ledger, observed_at = verify_inventory(plan, lease, exclusive=True)
            current, current_peers = scopes(boot.load_plan(BOOT))
            gate.require(first_ledger == second_ledger and observed_at > first_time
                         and stable_identity(before) == stable_identity(current) and peers == current_peers
                         and quiescent(UNIT) and protected_pending_baseline(plan) == (meta, prior, registry),
                         "V4_INJ_PENDING_PROOF_CHANGED")
            updated = refreshed_reservations(registry, observed_at, boot.now())
            snapshot = OPS / run
            OPS.mkdir(mode=0o700, exist_ok=True)
            capture_known_files(snapshot, (PENDING_EXPOSURE,), 1000)
            after_meta = {**meta, "sha256": gate.sha256(updated)}
            lease.assert_held()
            try:
                gate.require(read_known_file(PENDING_EXPOSURE, 1000) == (meta, prior),
                             "V4_INJ_PENDING_PREDECESSOR_CHANGED")
                restore_one(PENDING_EXPOSURE, updated, after_meta)
                gate.require(read_known_file(PENDING_EXPOSURE, 1000) == (after_meta, updated) and quiescent(UNIT),
                             "V4_INJ_PENDING_WRITE_READBACK_FAILED")
                boot.verify_shared(config)
            except BaseException:
                current_pending = read_known_file(PENDING_EXPOSURE, 1000)
                gate.require(current_pending in ((meta, prior), (after_meta, updated)),
                             "V4_INJ_PENDING_ROLLBACK_CONFLICT")
                if current_pending != (meta, prior):
                    restore_one(PENDING_EXPOSURE, prior, meta)
                gate.require(read_known_file(PENDING_EXPOSURE, 1000) == (meta, prior),
                             "V4_INJ_PENDING_ROLLBACK_FAILED")
                raise
        finally:
            lease.release()
    emit(PENDING_REFRESHED, sourceSha=SOURCE, patchSourceSha=plan["patchSourceSha"], ordersEnabled=False,
         holdSha256=plan["holdSha256"], verifiedAt=observed_at, priorSha256=meta["sha256"],
         currentSha256=after_meta["sha256"], signedSnapshots=2, **COUNTERS)


def reissue_evidence(plan, bundle, candidate, run, ci, campaign):
    config = boot.load_plan(BOOT)
    boot.verify_shared(config)
    state, peers = scopes(config)
    gate.require(quiescent(UNIT) and state["NRestarts"] == "0", "V4_INJ_EVIDENCE_REISSUE_REQUIRES_STOPPED_V4")
    verify_stopped_predecessor(config, {**plan["baseSha256"], **plan["preservedSha256"]})
    verify_runtime_permit()
    original, previous, until, pending_hash = read_reissue_predecessor(plan)
    plan_digest = gate.sha256(bundle)
    with account_lease(SOURCE, run) as lease:
        try:
            first_ledger, _ = verify_inventory(plan, lease, exclusive=True)
            emit(READY, sourceSha=SOURCE)
            signed = authorize(read_token(), candidate, run, ci, campaign, plan_digest, consume=True,
                               orders_enabled=False)
            current_plan = boot.load_plan(BOOT)
            current, current_peers = scopes(current_plan)
            gate.require(stable_identity(current) == stable_identity(state) and current_peers == peers
                         and current_plan == config and quiescent(UNIT)
                         and verify_inventory(plan, lease, exclusive=True)[0] == first_ledger
                         and read_reissue_predecessor(plan) == (original, previous, until, pending_hash),
                         "V4_INJ_EVIDENCE_REISSUE_PREDECESSOR_CHANGED")
            replacement = reissued_lease(previous, signed, plan_digest, boot.now(), until)
            raw = gate.canonical(replacement)
            snapshot = OPS / run
            OPS.mkdir(mode=0o700, exist_ok=True)
            capture_known_files(snapshot, (REFRESH_LEASE,), 0)
            expected = {**original[0], "sha256": gate.sha256(raw)}
            lease.assert_held()
            try:
                gate.require(read_known_file(REFRESH_LEASE, 0) == original
                             and read_known_file(PENDING_EXPOSURE, 1000)[0]["sha256"] == pending_hash,
                             "V4_INJ_EVIDENCE_LEASE_OR_RESERVATIONS_CHANGED")
                restore_one(REFRESH_LEASE, raw, expected)
                gate.require(read_known_file(REFRESH_LEASE, 0) == (expected, raw) and quiescent(UNIT),
                             "V4_INJ_EVIDENCE_LEASE_REISSUE_READBACK_FAILED")
                require_refresh_lease(plan["holdSha256"], boot.now())
                gate.require(boot.load_plan(BOOT) == config, "V4_INJ_EVIDENCE_REISSUE_BOOT_CHANGED")
                boot.verify_shared(config)
            except BaseException:
                current_lease = read_known_file(REFRESH_LEASE, 0)
                gate.require(current_lease in (original, (expected, raw)), "V4_INJ_EVIDENCE_LEASE_ROLLBACK_CONFLICT")
                if current_lease != original:
                    restore_one(REFRESH_LEASE, original[1], original[0])
                gate.require(read_known_file(REFRESH_LEASE, 0) == original,
                             "V4_INJ_EVIDENCE_LEASE_ROLLBACK_FAILED")
                raise
        finally:
            lease.release()
    emit(LEASE_REISSUED, sourceSha=SOURCE, patchSourceSha=plan["patchSourceSha"], ordersEnabled=False,
         holdSha256=plan["holdSha256"], leaseSha256=expected["sha256"],
         expiresAt=replacement["expiresAt"], **COUNTERS)


def verify_runtime_permit():
    tsx = gate._validate_tsx_runtime_for_release(release=RELEASE, tsx=RELEASE / "node_modules/.bin/tsx")
    result = subprocess.run(["/usr/sbin/runuser", "-u", "deploy", "--", "/usr/bin/node", str(tsx), "-e",
                             PREDECESSOR_PERMIT_PROBE, SOURCE, BUNDLE_GOAL, str(CERTIFICATE)],
                            cwd=RELEASE, env={"PATH": "/usr/bin:/bin"}, capture_output=True, text=True, timeout=20)
    gate.require(result.returncode == 0 and result.stdout.strip() == "V4_INJ_PREDECESSOR_PERMIT_VERIFIED",
                 "V4_INJ_PREDECESSOR_PERMIT_NOT_VERIFIED")


def observe(plan, config, old_pid, peers, started, run):
    row = next(row for row in config["runners"] if row["scope"] == SCOPE)
    deadline = time.monotonic() + 540
    times = []
    new_pid = None
    producer = None
    while time.monotonic() < deadline:
        state, current_peers = scopes(config)
        gate.require(current_peers == peers and state["NRestarts"] == "0", "V4_INJ_PROCESS_CHANGED")
        if active(state):
            pid = int(state["MainPID"])
            gate.require(pid != old_pid and new_pid in (None, pid), "V4_INJ_MAIN_PID_CHANGED")
            new_pid = pid
            ticks = {}
            stamp = boot.tick_at(row, pid, started, capture=ticks)
            tick = ticks.get(SCOPE, {})
            acceptable = tick.get("status") == "submitted" or (
                tick.get("status") == "observing" and tick.get("reason") in
                ("NO_NATIVE_ENTRY_CANDIDATES", "NO_FRESH_NON_DUPLICATE_CANDIDATE", "NO_ACTION")
            )
            if stamp and acceptable and (not times or times[-1] < stamp):
                child = tick["mainPid"]
                gate.require(producer in (None, child), "V4_INJ_TICK_PRODUCER_CHANGED")
                producer = child
                verified_mount(child, {**plan["filesSha256"], **plan["preservedSha256"]})
                verify_authority(child)
                times.append(stamp)
                emit("V4_INJ_CYCLE_VERIFIED", sourceSha=SOURCE, pid=pid, producerPid=child, cycle=len(times), tickAt=stamp)
                if len(times) == 3:
                    with account_lease(SOURCE, run) as lease:
                        try:
                            verify_inventory(plan, lease, exclusive=False)
                            stable, other = scopes(config)
                            gate.require(active(stable) and int(stable["MainPID"]) == pid and other == peers,
                                         "V4_INJ_PROCESS_CHANGED")
                        finally:
                            lease.release()
                    return pid, producer, times
        elif new_pid is not None or state["ActiveState"] == "failed":
            raise RuntimeError("V4_INJ_RUNNER_STOPPED")
        time.sleep(4)
    raise RuntimeError("V4_INJ_THREE_CYCLES_MISSING")


def execute(plan, bundle, candidate, run, ci, campaign, payload, original):
    config = boot.load_plan(BOOT)
    boot.verify_shared(config)
    require_refresh_lease(plan["holdSha256"], boot.now())
    require_fresh_pending()
    verify_runtime_permit()
    gate._wait_for_live_dd_observer(SOURCE, "V4")
    gate.require(active(boot.run_state(BROKER)) and boot.sysctl("is-active", REFRESH) == "active",
                 "V4_INJ_EVIDENCE_SERVICES_NOT_READY")
    before, peers = scopes(config)
    was_running = active(before)
    settled = plan.get("settledStop")
    settlement_archive = None
    if settled is not None:
        from disdex_v4_inj_stop_settlement import witness

        gate.require(not was_running and quiescent(UNIT), "V4_INJ_SETTLEMENT_REQUIRES_STOPPED_V4")
        settlement = {**settled, **plan["position"]}
        if "previousRunId" in settled:
            archive = OPS / settled["previousRunId"] / "pre-settlement"
            gate.trusted_dir(archive, 0o700)
            metadata, settlement_archive = read_known_file(archive / "000.bin", 0)
            gate.require(metadata == {"sha256": settled["beforeSha256"], "uid": 0, "gid": 0, "mode": 0o400}
                         and bool(settlement_archive), "V4_INJ_SETTLEMENT_ARCHIVE_CHANGED")
    gate.require(before["NRestarts"] == "0" and (was_running or quiescent(UNIT)),
                 "V4_INJ_PREDECESSOR_NOT_READY")
    old_pid = int(before["MainPID"])
    predecessor_digests = {**plan["baseSha256"], **plan["preservedSha256"]}
    if was_running:
        verified_mount(old_pid, predecessor_digests)
    else:
        verify_stopped_predecessor(config, predecessor_digests)
    artifact_dir = ARTIFACTS / gate.sha256(bundle)
    dropin, artifacts = render(config, payload, artifact_dir)
    refresh_dropin, refresh_artifacts = prepare_refresh(plan, artifact_dir)
    artifacts.update(refresh_artifacts)
    row = next(row for row in config["runners"] if row["scope"] == SCOPE)
    row["artifacts"] += [[str(path), gate.sha256(raw)] for path, raw in refresh_artifacts.items()]
    paths = [BOOT, DROPIN, REFRESH_DROPIN]
    changes = {DROPIN: dropin, REFRESH_DROPIN: refresh_dropin, BOOT: gate.canonical(config)}
    expected = {p: {"sha256": gate.sha256(raw), "mode": 0o444, "uid": 0, "gid": 0}
                for p, raw in changes.items()}
    snapshot = OPS / run
    digest = None
    stop_requested = False
    try:
        with account_lease(SOURCE, run) as lease:
            try:
                if settled is None:
                    book, _ = verify_inventory(plan, lease, exclusive=True)
                else:
                    lease.assert_held()
                    evidence = settled["evidenceSha256"] if settlement_archive is not None else None
                    first_proof = witness(RELEASE, SOURCE, STATE, settlement, lease,
                                          evidence=evidence, archive=settlement_archive)
                    book = first_proof["ledgerSha256"]
                    gate.require(first_proof["evidenceSha256"] == settled["evidenceSha256"],
                                 "V4_INJ_SETTLEMENT_PLAN_PROOF_CHANGED")
                emit(READY, sourceSha=SOURCE)
                authorize(read_token(), candidate, run, ci, campaign, gate.sha256(bundle), consume=True, orders_enabled=True)
                state, other = scopes(boot.load_plan(BOOT))
                gate.require(stable_identity(state) == stable_identity(before) and other == peers
                             and read_known_file(STATE, 1000)[0]["sha256"] == book
                             and all(read_known_file(p, 0) == original[p] for p in paths),
                             "V4_INJ_BASELINE_CHANGED")
                require_refresh_lease(plan["holdSha256"], boot.now())
                require_fresh_pending()
                if not was_running:
                    gate.require(quiescent(UNIT), "V4_INJ_PREDECESSOR_NOT_QUIESCENT")
                    verify_stopped_predecessor(boot.load_plan(BOOT), predecessor_digests)
                lease.assert_held()
                OPS.mkdir(mode=0o700, exist_ok=True)
                ARTIFACTS.mkdir(mode=0o755, exist_ok=True)
                gate.trusted_dir(ARTIFACTS, 0o755)
                install_or_verify_artifacts(artifact_dir, artifacts)
                digest = capture_known_files(snapshot, paths, 0)
                if settled is not None:
                    # Saving a real venue fill is append-only. A subsequent rollback restores
                    # the service configuration and keeps the verified venue settlement.
                    if settlement_archive is None:
                        capture_known_files(snapshot / "pre-settlement", (STATE,), 1000)
                    lease.assert_held()
                    proof = witness(RELEASE, SOURCE, STATE, settlement, lease,
                                    evidence=settled["evidenceSha256"], archive=settlement_archive)
                    lease.assert_held()
                    gate.require(proof["observedAt"] > first_proof["observedAt"]
                                 and read_known_file(STATE, 1000)[0]["sha256"] == proof["ledgerSha256"],
                                 "V4_INJ_SETTLEMENT_READBACK_CHANGED")
                    require_fresh_pending()
                    boot.verify_shared(config)
                stop_requested = True
                if was_running:
                    service("stop")
                gate.require(quiescent(UNIT), "V4_INJ_NOT_QUIESCENT")
                verify_inventory(plan, lease, exclusive=True)
                REFRESH_DROPIN.parent.mkdir(mode=0o755, exist_ok=True)
                gate.trusted_dir(REFRESH_DROPIN.parent, 0o755)
                for path, raw in changes.items():
                    restore_one(path, raw, expected[path])
                    gate.require(read_known_file(path, 0) == (expected[path], raw), "V4_INJ_WRITE_READBACK_FAILED")
                boot.sysctl("daemon-reload")
                scopes(config)
                refresh_evidence()
                verify_inventory(plan, lease, exclusive=True)
                lease.assert_held()
                started = boot.now()
                service("start")
            finally:
                lease.release()
        pid, child, times = observe(plan, config, old_pid, peers, started, run)
    except BaseException as error:
        reason = str(error)
        if re.fullmatch(r"[A-Z][A-Z_0-9:]{3,125}", reason):
            print(reason, file=sys.stderr, flush=True)
        if stop_requested:
            try:
                with account_lease(SOURCE, run) as lease:
                    try:
                        verify_inventory(plan, lease, exclusive=True)
                        service("stop")
                        gate.require(quiescent(UNIT), "V4_INJ_NOT_QUIESCENT")
                        restore_known_files(snapshot, paths, digest, expected, 0)
                        boot.sysctl("daemon-reload")
                        scopes(boot.load_plan(BOOT))
                        if was_running:
                            service("start")
                    finally:
                        lease.release()
                emit(ROLLED_BACK, sourceSha=SOURCE, **COUNTERS)
            except BaseException as error:
                raise RuntimeError("V4_INJ_ROLLBACK_REQUIRES_SIGNED_AUDIT") from error
        raise
    emit(DONE, sourceSha=SOURCE, patchSourceSha=plan["patchSourceSha"], pid=pid, producerPid=child,
         cycles=times, snapshotSha256=digest, holdSha256=plan["holdSha256"], ordersEnabled=True, **COUNTERS)


def main():
    candidate, run, ci, campaign, mode = sys.argv[1:]
    gate.require(os.geteuid() == 0 and gate.SHA_RE.fullmatch(candidate) and gate.RUN_ID_RE.fullmatch(run)
                 and gate.RUN_ID_RE.fullmatch(ci) and gate.SHA256_RE.fullmatch(campaign)
                 and mode in ("cutover", "reissue-evidence", "refresh-protected-pending"), "V4_INJ_INVALID_INVOCATION")
    stage = Path(__file__).resolve().parent
    gate.trusted_dir(stage, 0o700)
    raw = immutable_bytes(stage / "plan.json", 0o400)
    plan = json.loads(raw)
    gate.require(plan["schema"] == "disdex-v4-inj-protected-cutover/v1" and plan["scope"] == SCOPE
                 and plan["sourceSha"] == SOURCE and plan["ordersEnabled"] is (mode == "cutover")
                 and gate.SHA_RE.fullmatch(plan["patchSourceSha"]) and set(plan["filesSha256"]) == set(FILES)
                 and set(plan["baseSha256"]) == set(FILES), "V4_INJ_PLAN_INVALID")
    for name, digest in plan["executorsSha256"].items():
        gate.require(re.fullmatch(r"disdex_[a-z0-9_]+\.py", name)
                     and gate.sha256(immutable_bytes(stage / name, 0o400)) == digest, "V4_INJ_EXECUTOR_MISMATCH")
    if "settledStop" in plan:
        settled = plan["settledStop"]
        plan_digests = {"beforeSha256", "evidenceSha256"}
        resume_digests = plan_digests | {"committedLedgerSha256"}
        fresh = set(settled) == plan_digests
        resume = (set(settled) == resume_digests | {"previousRunId"}
                  and gate.RUN_ID_RE.fullmatch(settled["previousRunId"])
                  and settled["committedLedgerSha256"] != settled["beforeSha256"])
        gate.require(
            mode == "cutover" and "disdex_v4_inj_stop_settlement.py" in plan["executorsSha256"]
            and (fresh or resume)
            and all(gate.SHA256_RE.fullmatch(settled[key]) for key in (resume_digests if resume else plan_digests)),
            "V4_INJ_SETTLEMENT_PLAN_INVALID",
        )
    payload = {name: immutable_bytes(stage / (Path(name).name + ".src"), 0o400,
                                     release_digest=plan["filesSha256"][name]) for name in FILES}
    lock = boot.OPS / "deployment-execution.lock"
    boot.trusted(lock)
    with os.fdopen(os.open(lock, os.O_RDONLY | os.O_NOFOLLOW), "rb") as fd:
        acquire_deployment_lock(fd.fileno())
        original = {path: read_known_file(path, 0) for path in (BOOT, DROPIN, REFRESH_DROPIN)}
        gate.require(original[DROPIN] == original[REFRESH_DROPIN] == (None, None) and
                     original[BOOT][0] == {"sha256": plan["bootSha256"], "uid": 0, "gid": 0, "mode": 0o444}
                     and gate.sha256(boot.PINS.read_bytes()) == plan["pinsSha256"]
                     and gate.sha256(gate.HOLD_PATH.read_bytes()) == plan["holdSha256"], "V4_INJ_PINNED_BASELINE_CHANGED")
        if mode == "reissue-evidence":
            gate.require(all(gate.SHA256_RE.fullmatch(plan.get(key, ""))
                             for key in ("refreshLeaseBeforeSha256", "releasedReservationsSha256")),
                         "V4_INJ_EVIDENCE_REISSUE_PLAN_INVALID")
            reissue_evidence(plan, raw, candidate, run, ci, campaign)
        elif mode == "refresh-protected-pending":
            gate.require(all(gate.SHA256_RE.fullmatch(plan.get(key, ""))
                             for key in ("pendingMaintenanceReceiptSha256", "pendingBeforeSha256",
                                         "releasedReservationsSha256")),
                         "V4_INJ_PENDING_REFRESH_PLAN_INVALID")
            refresh_protected_pending(plan, raw, candidate, run, ci, campaign)
        else:
            execute(plan, raw, candidate, run, ci, campaign, payload, original)


if __name__ == "__main__":
    signal.signal(signal.SIGTERM, interrupted)
    signal.signal(signal.SIGHUP, interrupted)
    try:
        main()
    except Exception as exc:
        name = str(exc)
        sys.exit(name if re.fullmatch(r"[A-Z][A-Z_0-9:]{3,125}", name) else "V4_INJ_CUTOVER_FAILED")
