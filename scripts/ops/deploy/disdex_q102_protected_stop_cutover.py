"""Order-free same-pin Q102 cutover. Exact signed inventory is required under the account lease."""
from __future__ import annotations

import argparse
from copy import deepcopy
from decimal import Decimal
import json
import os
from pathlib import Path
import re
import subprocess
import sys
import time

import disdex_runner_scoped_order_enable as gate
import disdex_stable4_pinned_boot_restore as boot
from disdex_aster_capacity_account_lease import account_lease
from disdex_aster_capacity_config_packet import immutable_bytes
from disdex_aster_capacity_joint_approval import BUNDLE_GOAL, NONCES, PUBLIC_KEY
from disdex_aster_capacity_recovery_files import capture_known_files, read_known_file, restore_known_files, restore_one
from disdex_owner_approval import acquire_deployment_lock, verify


Q102 = "QUALITY102_CAUSAL_V1"
Q102_SHA = "daf9d8990f67f45ffd37b2d7fe2d4f43deac03c6"
V4_SHA = "24d3bd0ccc739e02a01a1e9c1794aed7f77c1572"
UNIT = f"disdex-quality102-causal-v1@{Q102_SHA}.service"
TARGET = gate.RELEASE_ROOT / Q102_SHA / "lib/disdex-quality102-causal-v1-runner.ts"
READER = gate.RELEASE_ROOT / V4_SHA
BOOT = boot.INSTALL / "plan.json"
STATE = Path("/var/lib/disdex/quality102-causal-v1/state.json")
DROPIN = Path("/etc/systemd/system") / (UNIT + ".d") / "zzzzzzzzzzzz-q102-owned-stop.conf"
ARTIFACTS = Path("/etc/disdex/q102-owned-stop-overlays")
CURRENT = boot.OPS / "current-plan.json"
APPROVALS = Path("/home/deploy/disdex-ui/shared/data/deploy-approvals.json")
BOOT_SHA = "e88f18c26ac6ec7c933c742ebddf41933753a5174dc4cf90eabaa48509043762"
CURRENT_SHA = "a24c2ac1d6a9c456360a7b11c7c51f3b04306fce31d61d54565e71db3b6d4b9f"
HOLD_SHA = "928a1c83b08c6445211639631ed69ccf7ea935741cb21786c41fc63e294322cf"
OLD_SHA = "5f5e87b212a9fb3a3a61fdbd1c726d24bb9ed3d540c99401aa7f3a5cfd36e106"
PATCH_SHA = "123ebce27ee3f6a02922eb7401c5dfaa73ccee5e1f674613e4e3965d72f91fd2"
CANDIDATE = "b7a61893439056abe7c58c0033f49969703b736d"
READER_SHA = "008a119adcabdaf49f5bbd828b053b651e3dc40cfe26327e749be6f81eb37ce8"
COUNTS = {"ordersSent": 0, "cancelsSent": 0, "positionChangesSent": 0}
PLAN = {"schema": "disdex-q102-protected-stop-cutover/v1", "scope": Q102,
        "runtimeSha": Q102_SHA, "readerSha": V4_SHA, "patchSourceSha": CANDIDATE,
        "oldRunnerSha256": OLD_SHA, "patchSha256": PATCH_SHA, "installedBootSha256": BOOT_SHA,
        "currentPlanSha256": CURRENT_SHA, "holdSha256": HOLD_SHA,
        "existingOrderAuthorityOnly": True, "ordersEnabled": True}

SIGNED_READ = r"""
import { AsterV3Client } from "./lib/aster-v3-client.ts";
const readonly = (input, init) => {
  const url = new URL(String(input));
  if (init?.method !== "GET" || init.body || url.origin !== "https://fapi.asterdex.com" ||
      !["/fapi/v3/positionRisk","/fapi/v3/openOrders"].includes(url.pathname) ||
      !url.searchParams.has("signature")) throw Error("Q102_PROTECTED_GET_ONLY");
  return fetch(input, {...init, redirect:"error"});
};
async function main() {
  const client = new AsterV3Client({baseUrl:process.env.ASTER_FUTURES_BASE_URL,
    userAddress:process.env.ASTER_USER_ADDRESS, privateKey:process.env.ASTER_API_PRIVATE_KEY,
    fetchImpl:readonly, requestTimeoutMs:10000, readOnlyRateLimitMaxRetries:0});
  if (!client.hasTradingCredentials()) throw Error("Q102_PROTECTED_CREDENTIALS_UNAVAILABLE");
  const read = async get => {
    for (let attempt=0; ; attempt++) {
      try { return await get(); }
      catch (error) {
        const wait=/^ASTER_GLOBAL_RATE_BUDGET_SATURATED:([0-9]{1,4})$/.exec(error?.message);
        if (!wait || attempt === 2 || +wait[1]>5000) throw error;
        await new Promise(resolve=>setTimeout(resolve,+wait[1]+500));
      }
    }
  };
  const orders=await read(()=>client.getOpenOrders());
  const positions=await read(()=>client.getPositions());
  console.log(JSON.stringify({positions,orders,observedAt:Date.now()}));
}
main().catch(()=>{process.exitCode=1;});
"""


def read_inventory():
    immutable_bytes(READER / "lib/aster-v3-client.ts", 0o444, release_digest=READER_SHA)
    gate._validate_tsx_runtime_for_release(release=READER, tsx=READER / "node_modules/.bin/tsx")
    command = (
        'set -ae; for f in /etc/disdex/disdex-v13d-v11eq-v96.env '
        '/etc/disdex/disdex-v12-pengu-v2-v52.env /etc/disdex/disdex-v12-v4.env; do . "$f"; done; set +a; '
        'export DISDEX_ACCOUNT_LOCK_PATH=/var/lib/disdex/shared/account-order.lock '
        'DISDEX_ASTER_GLOBAL_RATE_BUDGET_PATH=/var/lib/disdex/shared/aster-rate-budget.json; '
        'exec /usr/bin/node node_modules/tsx/dist/cli.mjs -e "$1"'
    )
    gate.wait_for_aster_rate_budget_quiet(max_attempts=12)
    result = subprocess.run(["/bin/bash", "-c", command, "q102-signed-inventory", SIGNED_READ],
                            cwd=READER, capture_output=True, text=True, timeout=48)
    gate.require(result.returncode == 0, "Q102_PROTECTED_SIGNED_GET_FAILED")
    record = json.loads(result.stdout)
    stamp = record["observedAt"]
    gate.require(type(stamp) is int and 0 <= boot.now() - stamp <= 30_000, "Q102_PROTECTED_SIGNED_GET_STALE")
    return record


def number(value):
    x = Decimal(str(value))
    gate.require(x.is_finite(), "Q102_PROTECTED_NONFINITE_VENUE_VALUE")
    return x


def protection_identity(state, inventory):
    """Compare the single signed position and STOP to Q102's durable held state."""
    gate.require(state.get("version") == 1 and state.get("mode") == "LIVE"
                 and state.get("strategyId") == Q102 and state.get("runtimeCommitSha") == Q102_SHA
                 and state.get("pending") is None, "Q102_PROTECTED_STATE_CHANGED")
    position = state.get("position") or {}
    stop = position.get("residentStop") or {}
    rows, orders = inventory["positions"], inventory["orders"]
    gate.require(isinstance(rows, list) and isinstance(orders, list), "Q102_PROTECTED_SIGNED_SHAPE")
    held = [row for row in rows if number(row["positionAmt"]) != 0]
    gate.require(len(held) == len(orders) == 1, "Q102_PROTECTED_VENUE_EXPOSURE_CHANGED")
    actual, order = held[0], orders[0]
    symbol = position.get("symbol")
    qty, price = number(position["quantity"]), number(stop["stopPrice"])
    client_id, order_id = stop.get("clientOrderId"), str(stop.get("orderId"))
    original, executed = number(order["origQty"]), number(order["executedQty"])
    gate.require(symbol == "OPUSDT" and type(position.get("side")) is int and position["side"] == -1
                 and actual.get("positionSide") in ("SHORT", "BOTH")
                 and number(actual["positionAmt"]) == -qty and qty > 0
                 and number(actual["entryPrice"]) == number(position["entryPrice"]) > 0
                 and stop.get("protected") is True and stop.get("readBackStatus") == "VERIFIED"
                 and actual.get("symbol") == order.get("symbol") == stop.get("symbol") == symbol
                 and order.get("side") == stop.get("side") == "BUY"
                 and order.get("reduceOnly") is True and order.get("type") == "STOP_MARKET"
                 and order.get("status") in ("NEW", "PARTIALLY_FILLED")
                 and re.fullmatch("q102-stop-[a-f0-9]{22}", client_id or "")
                 and client_id == order.get("clientOrderId")
                 and re.fullmatch("[1-9][0-9]{0,29}", order_id) and order_id == str(order.get("orderId"))
                 and 0 <= executed < original and original == number(stop["originalQuantity"])
                 and number(stop["quantity"]) == original - executed == qty
                 and number(order["stopPrice"]) == price > 0, "Q102_PROTECTED_STOP_IDENTITY_MISMATCH")
    return (symbol, position["entryTs"], qty, number(actual["entryPrice"]),
            client_id, order_id, price, original, executed, order["status"])


def scope_identity(state):
    return tuple(state[k] for k in ("ActiveState", "SubState", "MainPID", "NRestarts", "WorkingDirectory"))


def account_proof(lease, config):
    lease.assert_held()
    boot.verify_shared(config)
    meta, state = read_known_file(STATE, 1000)
    gate.require(meta is not None and meta["uid"] == 1000, "Q102_PROTECTED_STATE_OWNER_MISMATCH")
    proof = protection_identity(json.loads(state), read_inventory())
    lease.assert_held()
    gate.require(read_known_file(STATE, 1000) == (meta, state), "Q102_PROTECTED_STATE_CHANGED_DURING_GET")
    boot.verify_shared(config)
    return proof, meta["sha256"]


def bind_target(unit, target):
    matching = []
    for prop in ("BindPaths", "BindReadOnlyPaths"):
        for entry in boot.sysctl("show", unit, "-p", prop, "--value").split():
            columns = entry.split(":")
            source = Path(columns[0])
            dest = Path(columns[1]) if len(columns) > 1 else source
            gate.require(dest not in target.parents, "Q102_PROTECTED_PARENT_BIND")
            if dest == target:
                gate.require(prop == "BindReadOnlyPaths", "Q102_PROTECTED_WRITABLE_BIND")
                matching.append(source)
    gate.require(len(matching) <= 1, "Q102_PROTECTED_DUPLICATE_BIND")
    return matching[0] if matching else None


def validate_authority(args, plan_digest):
    now = boot.now()
    record = gate._read_bundle_approval_store(APPROVALS, BUNDLE_GOAL, run_id=args.run, now_ms=now)
    claim = record.get("goalActiveClaim") or {}
    gate.require(claim.get("candidateSha") == args.candidate and claim.get("ciRunId") == args.ci
                 and claim.get("planSha256") == args.campaign and 0 <= now - claim["claimedAt"] <= 300_000,
                 "Q102_PROTECTED_OWNER_CLAIM_MISMATCH")
    gate.root_immutable(PUBLIC_KEY)
    token = sys.stdin.readline(16386).strip()
    payload = verify(token, PUBLIC_KEY, gate.REPO, args.candidate, gate.BUNDLE_SCOPE, gate.OWNER, plan_digest,
                     nonce_dir=None, orders_enabled=True)
    gate.require(payload["issuedAt"] >= claim["claimedAt"] // 1000, "Q102_PROTECTED_OWNER_TOKEN_STALE")
    verify(token, PUBLIC_KEY, gate.REPO, args.candidate, gate.BUNDLE_SCOPE, gate.OWNER, plan_digest,
           nonce_dir=NONCES, orders_enabled=True)


def stopped(unit):
    state = boot.run_state(unit)
    gate.require(state["ActiveState"] in ("inactive", "failed") and state["MainPID"] == "0",
                 "Q102_PROTECTED_UNIT_NOT_STOPPED")


def mounted(pid, expected):
    path = Path("/proc") / str(pid) / "root" / TARGET.relative_to("/")
    gate.require(gate.sha256(path.read_bytes()) == expected, "Q102_PROTECTED_MOUNT_READBACK_MISMATCH")


def topology(config, peers):
    states = boot.inspect_units(config)
    gate.require(states[Q102]["OrderPermitCurrent"], "Q102_PROTECTED_PERMIT_NOT_CURRENT")
    gate.require(all(scope_identity(states[k]) == state for k, state in peers.items()),
                 "Q102_PROTECTED_PEER_CHANGED")
    return states[Q102]


def apply(config, raw, patch, digest, args):
    row = next(x for x in config["runners"] if x["scope"] == Q102)
    states = boot.inspect_units(config)
    initial = states[Q102]
    peers = {scope: scope_identity(state) for scope, state in states.items() if scope != Q102}
    gate.require(initial["OrderPermitCurrent"] and initial["ActiveState"] == "active"
                 and initial["SubState"] == "running" and int(initial["MainPID"]) > 0,
                 "Q102_PROTECTED_UNIT_NOT_READY")
    mounted(int(initial["MainPID"]), OLD_SHA)
    destination = ARTIFACTS / digest
    module = destination / "runner.ts"
    sums = destination / "sha256sums"
    checksums = f"{PATCH_SHA}  {module}\n".encode()
    dropin = (f"[Service]\nBindReadOnlyPaths={module}:{TARGET}\n"
              f"ExecStartPre=/usr/bin/sha256sum --strict --check {sums}\n").encode()
    files = {module: patch, sums: checksums, DROPIN: dropin}
    successor = deepcopy(config)
    owner = next(x for x in successor["runners"] if x["scope"] == Q102)
    owner["artifacts"] += [[str(p), gate.sha256(contents)] for p, contents in files.items()]
    after = gate.canonical(successor)
    expected = {p: {"sha256": gate.sha256(contents), "uid": 0, "gid": 0, "mode": 0o444}
                for p, contents in {DROPIN: dropin, BOOT: after}.items()}
    snapshot = Path(__file__).resolve().parent / "before"
    changed = False
    with account_lease(V4_SHA, args.run) as lease:
        try:
            prior = account_proof(lease, config)
            gate.require(scope_identity(topology(config, peers)) == scope_identity(initial),
                         "Q102_PROTECTED_PREDECESSOR_CHANGED")
            if args.mode == "preflight":
                return {"status": "Q102_PROTECTED_PREFLIGHT_PASS", "signedPositions": 1, "signedStops": 1}
            validate_authority(args, digest)
            gate.trusted_dir(DROPIN.parent)
            ARTIFACTS.mkdir(mode=0o755, exist_ok=True)
            gate.trusted_dir(ARTIFACTS)
            destination.mkdir(mode=0o755)
            gate.trusted_dir(destination)
            gate.install_exact(module, patch)
            gate.install_exact(sums, checksums)
            backup = capture_known_files(snapshot, (BOOT, DROPIN), 0)
            lease.assert_held()
            gate.require(immutable_bytes(BOOT, 0o444) == raw and read_known_file(STATE, 1000)[0]["sha256"] == prior[1],
                         "Q102_PROTECTED_BEFORE_STOP_CHANGED")
            changed = True
            boot.sysctl("stop", UNIT)
            stopped(UNIT)
            gate.require(account_proof(lease, config) == prior, "Q102_PROTECTED_BEFORE_SWITCH_STOP_CHANGED")
            gate.install_exact(DROPIN, dropin)
            restore_one(BOOT, after, expected[BOOT])
            boot.sysctl("daemon-reload")
            gate.require(bind_target(UNIT, TARGET) == module, "Q102_PROTECTED_DROPIN_NOT_EFFECTIVE")
            stopped(UNIT)
            lease.assert_held()
            start = boot.now()
            boot.sysctl("start", UNIT)
            live = topology(successor, peers)
            pid = int(live["MainPID"])
            gate.require(live["ActiveState"] == "active" and live["SubState"] == "running"
                         and pid > 0 and pid != int(initial["MainPID"]),
                         "Q102_PROTECTED_SUCCESSOR_NOT_RUNNING")
            mounted(pid, PATCH_SHA)
            gate.require(account_proof(lease, successor) == prior, "Q102_PROTECTED_AFTER_SWITCH_STOP_CHANGED")
            gate.require(scope_identity(topology(successor, peers)) == scope_identity(live),
                         "Q102_PROTECTED_SUCCESSOR_RESTARTED")
            gate.require(immutable_bytes(BOOT, 0o444) == after, "Q102_PROTECTED_BOOT_READBACK_MISMATCH")
        except BaseException:
            if changed:
                # Restore only the exact known transaction while exposure is still provably unchanged.
                lease.assert_held()
                boot.sysctl("stop", UNIT)
                stopped(UNIT)
                gate.require(account_proof(lease, config) == prior, "Q102_PROTECTED_ROLLBACK_EXPOSURE_CHANGED")
                restore_known_files(snapshot, (BOOT, DROPIN), backup, expected, 0)
                boot.sysctl("daemon-reload")
                gate.require(bind_target(UNIT, TARGET) is None, "Q102_PROTECTED_ROLLBACK_BIND_CHANGED")
                boot.sysctl("start", UNIT)
                topology(config, peers)
            raise
        finally:
            lease.release()
    # Only after release can the normal runner take the lock and evaluate a genuine exit.
    deadline = time.monotonic() + 240
    while time.monotonic() < deadline:
        gate.require(scope_identity(topology(successor, peers)) == scope_identity(live),
                     "Q102_PROTECTED_SUCCESSOR_RESTARTED")
        received = {}
        tick_at = boot.tick_at(row, pid, start, capture=received)
        if tick_at is not None and received[Q102].get("status") == "held" \
                and received[Q102].get("reason") == "QUALITY102_CAUSAL_V1_POSITION_HELD":
            return {"status": "Q102_PROTECTED_CUTOVER_PASS", "signedPositions": 1, "signedStops": 1,
                    "pid": pid, "tickAt": tick_at, "bootSha256": gate.sha256(after)}
        time.sleep(4)
    raise RuntimeError("Q102_PROTECTED_OVERLAY_INSTALLED_DECISION_UNCONFIRMED")


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--mode", choices=("preflight", "apply"), required=True)
    parser.add_argument("--candidate", required=True)
    parser.add_argument("--run", required=True)
    parser.add_argument("--ci", required=True)
    parser.add_argument("--campaign", required=True)
    args = parser.parse_args()
    gate.require(os.geteuid() == 0 and gate.SHA_RE.fullmatch(args.candidate)
                 and gate.RUN_ID_RE.fullmatch(args.run) and gate.RUN_ID_RE.fullmatch(args.ci)
                 and gate.SHA256_RE.fullmatch(args.campaign), "Q102_PROTECTED_ARGUMENTS_INVALID")
    stage = Path(__file__).resolve().parent
    gate.trusted_dir(stage, 0o700)
    manifest = immutable_bytes(stage / "plan.json", 0o400)
    payload = immutable_bytes(stage / "runner.ts", 0o400)
    gate.require(json.loads(manifest) == PLAN and gate.sha256(payload) == PATCH_SHA,
                 "Q102_PROTECTED_PLAN_OR_PAYLOAD_CHANGED")
    with os.fdopen(os.open(boot.OPS / "deployment-execution.lock", os.O_RDONLY | os.O_NOFOLLOW), "rb") as lock:
        acquire_deployment_lock(lock.fileno())
        raw = immutable_bytes(BOOT, 0o444)
        config = boot.load_plan(BOOT)
        gate.require(gate.sha256(raw) == BOOT_SHA and config["holdSha256"] == HOLD_SHA
                     and read_known_file(CURRENT, 0)[0]["sha256"] == CURRENT_SHA,
                     "Q102_PROTECTED_PRODUCTION_PLAN_CHANGED")
        immutable_bytes(TARGET, 0o444, release_digest=OLD_SHA)
        gate.require(not DROPIN.exists() and not DROPIN.is_symlink() and bind_target(UNIT, TARGET) is None,
                     "Q102_PROTECTED_PREEXISTING_OVERLAY")
        report = apply(config, raw, payload, gate.sha256(manifest), args)
        print(json.dumps({**report, **COUNTS}, sort_keys=True), flush=True)


if __name__ == "__main__":
    try:
        main()
    except Exception as error:
        label = str(error).split(":", 1)[0]
        print(label if re.fullmatch("[A-Z][A-Z0-9_]{3,110}", label) else type(error).__name__, file=sys.stderr)
        sys.exit(1)
