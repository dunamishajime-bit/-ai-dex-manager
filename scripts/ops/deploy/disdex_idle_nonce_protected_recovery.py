"""Clear the exact flat IDLE nonce-review latch with a witnessed V4 resident STOP."""
import hashlib
import json
import os
from pathlib import Path
import re
import signal
import subprocess
import sys
import time
from decimal import Decimal

import disdex_runner_scoped_order_enable as gate
import disdex_stable4_pinned_boot_restore as boot
from disdex_aster_capacity_config_packet import immutable_bytes
from disdex_aster_capacity_recovery_files import capture_known_files, read_known_file, restore_one
from disdex_h48_stop8_permit_renewal import renewal_lease
from disdex_owner_approval import acquire_deployment_lock
from disdex_v4_budget_repair_live import active, authorize, interrupted, quiescent, read_token, stable_identity

IDLE = 'IDLE_PRIORITY_SHORT'
V4 = 'V12_V4'
SOURCE = '4a5718805a0935c9d86d36cddf7010e4a760ca5d'
V4_SOURCE = '24d3bd0ccc739e02a01a1e9c1794aed7f77c1572'
REVIEW = 'IDLE_RUNNER_FAIL_CLOSED:ASTER_NONCE_LOCK_BUSY'
IDLE_STATE = Path('/var/lib/disdex/idle-priority/state.json')
IDLE_RESIDUAL = IDLE_STATE.with_name('residual-long-state.json')
V4_STATE = Path('/var/lib/disdex/v12-v4/orders.json')
V4_HEALTH = V4_STATE.with_name('heartbeat.json')
BOOT = boot.INSTALL / 'plan.json'
CURRENT = boot.OPS / 'current-plan.json'
BACKUPS = boot.OPS / 'idle-nonce-protected-recovery'
SCHEMA = 'disdex-idle-nonce-protected-recovery/v1'
READY = 'IDLE_NONCE_PROTECTED_READY'
PREFLIGHT = 'IDLE_NONCE_PROTECTED_PREFLIGHT_PASS'
RECOVERED = 'IDLE_NONCE_STATE_RECOVERED'
APPLIED = 'IDLE_NONCE_PROTECTED_RECOVERY_PASS'
COUNTERS = {'ordersSent': 0, 'cancelsSent': 0, 'positionChangesSent': 0}
NO_SIGNAL = {'NO_NATIVE_ENTRY_CANDIDATES', 'NO_FRESH_NON_DUPLICATE_CANDIDATE'}

SIGNED_READ = r"""
import { AsterV3Client } from './lib/aster-v3-client.ts';
async function main() {
  const client = new AsterV3Client({baseUrl:process.env.ASTER_FUTURES_BASE_URL,
    userAddress:process.env.ASTER_USER_ADDRESS,privateKey:process.env.ASTER_API_PRIVATE_KEY,
    readOnlyRateLimitMaxRetries:0,requestTimeoutMs:10000});
  if (!client.hasTradingCredentials()) throw Error('IDLE_NONCE_SIGNED_CREDENTIALS_REQUIRED');
  const [positions, orders] = await Promise.all([client.getPositions(),client.getOpenOrders()]);
  console.log(JSON.stringify({at:Date.now(),positions,orders}));
}
main().catch(() => { process.exitCode=1; });
"""
READ_SHELL = """set -ae
for conf in /etc/disdex/disdex-v13d-v11eq-v96.env /etc/disdex/disdex-v12-pengu-v2-v52.env /etc/disdex/disdex-v12-v4.env; do . "$conf"; done
set +a
export HOME=/home/deploy DISDEX_ACCOUNT_LOCK_PATH=/var/lib/disdex/shared/account-order.lock
export DISDEX_ASTER_GLOBAL_RATE_BUDGET_PATH=/var/lib/disdex/shared/aster-rate-budget.json
exec /usr/sbin/runuser -u deploy --preserve-environment -- /usr/bin/node node_modules/tsx/dist/cli.mjs --eval "$1"
"""


def report(status, **fields):
    print(json.dumps({'status': status, 'sourceSha': SOURCE, **COUNTERS, **fields}, sort_keys=True), flush=True)


def validate_plan(plan):
    gate.require(plan.get('schema') == SCHEMA and plan.get('sourceSha') == SOURCE
                 and plan.get('v4SourceSha') == V4_SOURCE and plan.get('scope') == IDLE
                 and plan.get('ordersEnabled') is True and plan.get('review') == REVIEW
                 and plan.get('position') == {'symbol': 'INJUSDT', 'quantity': '3.5', 'side': 'LONG'},
                 'IDLE_NONCE_PLAN_SCOPE_INVALID')
    for key in ('bootSha256', 'currentSha256', 'pinsSha256', 'holdSha256', 'stopIdSha256'):
        gate.require(isinstance(plan.get(key), str) and gate.SHA256_RE.fullmatch(plan[key]),
                     'IDLE_NONCE_PLAN_HASH_INVALID')
    gate.require(type(plan.get('v4Pid')) is int and plan['v4Pid'] > 0
                 and type(plan.get('v4NodePid')) is int and plan['v4NodePid'] > 0,
                 'IDLE_NONCE_PLAN_PID_INVALID')


def read_deploy_state(path):
    metadata, raw = read_known_file(path, 1000)
    gate.require(metadata is not None and metadata['uid'] == 1000 and metadata['gid'] == 1000
                 and metadata['mode'] == 0o600, 'IDLE_NONCE_STATE_METADATA_INVALID')
    return metadata, raw, json.loads(raw)


def flat_idle(require_review):
    metadata, raw, state = read_deploy_state(IDLE_STATE)
    _, _, residual = read_deploy_state(IDLE_RESIDUAL)
    gate.require(state.get('schema') == 'disdex-idle-priority-state/v2' and state.get('runtimeSha') == SOURCE
                 and state.get('positions') == [] and state.get('pending') is None
                 and state.get('manualReview') == (REVIEW if require_review else None),
                 'IDLE_NONCE_STATE_NOT_EXACT_FLAT')
    gate.require(residual.get('schema') == 'disdex-idle-residual-long-state/v1'
                 and residual.get('runtimeSha') == SOURCE and residual.get('position') is None
                 and residual.get('pending') is None and residual.get('manualReview') is None,
                 'IDLE_NONCE_RESIDUAL_NOT_FLAT')
    return metadata, raw, state


def signed_protection(row, ledger, plan, now):
    def numeric(v):
        return Decimal(str(v))

    at, positions, orders = row['at'], row['positions'], row['orders']
    gate.require(type(at) is int and 0 <= now - at <= 30_000 and isinstance(positions, list)
                 and isinstance(orders, list), 'IDLE_NONCE_SIGNED_SNAPSHOT_INVALID')
    positions = [position for position in positions if numeric(position['positionAmt']) != 0]
    leg_rows = ledger['state']['legs']
    owned = [(key, leg) for key, leg in leg_rows.items() if leg.get('status') not in ('CLOSED', 'CANCELLED')]
    gate.require(ledger.get('releaseSha') == V4_SOURCE and ledger['state'].get('executionReview') is None
                 and len(positions) == len(orders) == len(owned) == 1, 'IDLE_NONCE_VENUE_POSITION_SET_CHANGED')
    qty = Decimal(plan['position']['quantity'])
    asset, order = positions[0], orders[0]
    leg_id, leg = owned[0]
    symbol = plan['position']['symbol']
    protection = ledger['protections'][leg_id]
    order_id = protection['stopClientOrderId']
    intent = ledger['intents'][order_id]
    unresolved = {key for key, item in ledger['intents'].items() if item.get('stage') != 'TERMINAL'}
    stop_price = numeric(order['stopPrice'])
    gate.require(asset['symbol'] == order['symbol'] == leg['candidate']['symbol'] == symbol
                 and numeric(asset['positionAmt']) == numeric(leg['qty']) == numeric(order['origQty']) == qty
                 and asset.get('positionSide') in ('LONG', 'BOTH') and leg['candidate']['effectiveSide'] == 'LONG'
                 and leg.get('status') == 'OPEN' and protection.get('phase') == 'STOP_CONFIRMED'
                 and numeric(protection['protectedQty']) == qty and unresolved == {order_id}
                 and intent.get('legId') == leg_id and intent.get('action') == 'STOP' and intent.get('stage') == 'ACKNOWLEDGED'
                 and order['clientOrderId'] == order_id and hashlib.sha256(order_id.encode()).hexdigest() == plan['stopIdSha256']
                 and order['type'] == 'STOP_MARKET' and order['status'] == 'NEW' and order['side'] == 'SELL'
                 and order['reduceOnly'] is True and numeric(order['executedQty']) == 0
                 and stop_price.is_finite() and stop_price > 0,
                 'IDLE_NONCE_RESIDENT_STOP_PROOF_FAILED')
    return {'at': at, 'position': plan['position'], 'stopIdSha256': plan['stopIdSha256'], 'trigger': str(stop_price)}


def witness(plan, expected=None):
    result = subprocess.run(['/bin/bash', '-c', READ_SHELL, 'idle-nonce-signed-reads', SIGNED_READ],
                            cwd=boot.RELEASES / V4_SOURCE, capture_output=True, timeout=34, check=False)
    gate.require(result.returncode == 0 and 0 < len(result.stdout) <= 2_000_000, 'IDLE_NONCE_SIGNED_GET_FAILED')
    proof = signed_protection(json.loads(result.stdout), json.loads(V4_STATE.read_bytes()), plan, boot.now())
    if expected is not None:
        gate.require(all(proof[key] == expected[key] for key in ('position', 'stopIdSha256', 'trigger')),
                     'IDLE_NONCE_PROTECTION_CHANGED_DURING_TRANSITION')
    return proof


def runner_row(plan, scope):
    return next(row for row in plan['runners'] if row['scope'] == scope)


def verify_baseline(plan, cfg, peers=None):
    for path, field in ((BOOT, 'bootSha256'), (CURRENT, 'currentSha256'), (boot.PINS, 'pinsSha256')):
        metadata, _ = read_known_file(path, 0)
        gate.require(metadata is not None and metadata['sha256'] == plan[field], 'IDLE_NONCE_ROOT_BASELINE_CHANGED')
    gate.require(cfg['holdSha256'] == plan['holdSha256'], 'IDLE_NONCE_GLOBAL_HOLD_CHANGED')
    boot.verify_shared(cfg)
    states = boot.inspect_units(cfg)
    gate.require(runner_row(cfg, IDLE)['sha'] == SOURCE and runner_row(cfg, V4)['sha'] == V4_SOURCE
                 and all(active(state) for key, state in states.items() if key != IDLE)
                 and states[IDLE]['OrderPermitCurrent'] and states[V4]['OrderPermitCurrent']
                 and int(states[V4]['MainPID']) == plan['v4Pid'], 'IDLE_NONCE_PIN_OR_PERMIT_CHANGED')
    if peers is not None:
        gate.require(all(stable_identity(state) == stable_identity(peers[key])
                         for key, state in states.items() if key != IDLE), 'IDLE_NONCE_PEER_CHANGED')
    health = boot.read_obj(V4_HEALTH)
    gate.require(health.get('mainPid') == plan['v4NodePid'] and health.get('runtimeSha') == V4_SOURCE
                 and health.get('operationMode') == 'CERTIFIED' and health.get('mode') == 'LIVE',
                 'IDLE_NONCE_V4_WORKER_CHANGED')
    return states


def verify_cycles(plan, cfg, peers, new_pid, started):
    deadline = time.monotonic() + 420
    cycles = []
    order_ready = []
    last = 0
    idle_ok = False
    while time.monotonic() < deadline:
        states = verify_baseline(plan, cfg, peers)
        idle = states[IDLE]
        gate.require(active(idle) and int(idle['MainPID']) == new_pid and idle['NRestarts'] == '0',
                     'IDLE_NONCE_TARGET_RESTARTED')
        idle_tick = boot.tick_at(runner_row(cfg, IDLE), new_pid, started)
        idle_ok = idle_ok or idle_tick is not None
        captured = {}
        stamp = boot.tick_at(runner_row(cfg, V4), plan['v4Pid'], started, capture=captured)
        if stamp is not None and stamp > last:
            last = stamp
            tick = captured[V4]
            gate.require(tick['mainPid'] == plan['v4NodePid'], 'IDLE_NONCE_V4_WORKER_CHANGED')
            if tick.get('newOrdersAllowed') is True or (tick['status'] == 'observing' and tick.get('reason') in NO_SIGNAL):
                cycles.append(stamp)
                order_ready.append(tick['newOrdersAllowed'] is True)
            else:
                cycles.clear()
                order_ready.clear()
            if idle_ok and len(cycles) >= 3:
                return cycles[-3:], order_ready[-3:]
        time.sleep(4)
    raise ValueError('IDLE_NONCE_THREE_VERIFIED_V4_CYCLES_MISSING')


def repair(plan, cfg, peers, proof, run, token_claim):
    unit = runner_row(cfg, IDLE)['unit']
    BACKUPS.mkdir(mode=0o700, exist_ok=True)
    gate.trusted_dir(BACKUPS, 0o700)
    snapshot = BACKUPS / run
    with renewal_lease(run) as lease:
        current = verify_baseline(plan, cfg, peers)
        gate.require(stable_identity(current[IDLE]) == stable_identity(peers[IDLE]), 'IDLE_NONCE_TARGET_CHANGED')
        metadata, original, state = flat_idle(require_review=True)
        witness(plan, proof)
        lease.assert_held()
        token_claim()
        saved = capture_known_files(snapshot, [IDLE_STATE], 1000)
        replacement = gate.canonical({**state, 'manualReview': None, 'updatedAt': boot.now()})
        stopped = False
        try:
            stopped = True
            boot.sysctl('stop', unit)
            gate.require(quiescent(unit), 'IDLE_NONCE_TARGET_NOT_QUIESCENT')
            gate.require(read_known_file(IDLE_STATE, 1000) == (metadata, original), 'IDLE_NONCE_STATE_MOVED')
            lease.assert_held()
            restore_one(IDLE_STATE, replacement, metadata)
            flat_idle(require_review=False)
            witness(plan, proof)
            lease.assert_held()
            started = boot.now()
            boot.sysctl('start', unit)
            new_pid = int(boot.run_state(unit)['MainPID'])
            gate.require(new_pid > 0 and new_pid != int(peers[IDLE]['MainPID']), 'IDLE_NONCE_TARGET_NOT_RESTARTED')
        except BaseException:
            if stopped and quiescent(unit):
                witness(plan, proof)
                lease.assert_held()
                _, present = read_known_file(IDLE_STATE, 1000)
                gate.require(present in (original, replacement), 'IDLE_NONCE_ROLLBACK_STATE_MOVED')
                if present == replacement:
                    restore_one(IDLE_STATE, original, metadata)
                boot.sysctl('start', unit)
            raise
    return saved, new_pid, started


def main():
    candidate, run, ci, campaign, mode = sys.argv[1:]
    gate.require(os.geteuid() == 0 and gate.SHA_RE.fullmatch(candidate) and gate.RUN_ID_RE.fullmatch(run)
                 and gate.RUN_ID_RE.fullmatch(ci) and gate.SHA256_RE.fullmatch(campaign)
                 and mode in ('preflight', 'execute'), 'IDLE_NONCE_ROOT_ARGS_INVALID')
    stage = Path(__file__).resolve().parent
    gate.trusted_dir(stage, 0o700)
    raw = immutable_bytes(stage / 'plan.json', 0o400)
    plan = json.loads(raw)
    validate_plan(plan)
    manifest = plan['executorsSha256']
    gate.require(Path(__file__).name in manifest and len(manifest) <= 40, 'IDLE_NONCE_EXECUTOR_SET_INVALID')
    for name, digest in manifest.items():
        gate.require(re.fullmatch(r'disdex_[a-z0-9_]+\.py', name)
                     and gate.sha256(immutable_bytes(stage / name, 0o400)) == digest, 'IDLE_NONCE_EXECUTOR_CHANGED')
    with os.fdopen(os.open(boot.OPS / 'deployment-execution.lock', os.O_RDONLY | os.O_NOFOLLOW), 'rb') as lock:
        acquire_deployment_lock(lock.fileno())
        cfg = boot.load_plan(BOOT)
        peers = verify_baseline(plan, cfg)
        gate.require(active(peers[IDLE]), 'IDLE_NONCE_TARGET_NOT_ACTIVE')
        flat_idle(require_review=True)
        proof = witness(plan)
        if mode == 'preflight':
            report(PREFLIGHT, signedAt=proof['at'], holdSha256=plan['holdSha256'], position=plan['position'])
            return
        report(READY)
        token = read_token()
        authorize(token, candidate, run, ci, campaign, gate.sha256(raw))

        def token_claim():
            authorize(token, candidate, run, ci, campaign, gate.sha256(raw), consume=True)

        snapshot, target_pid, started = repair(plan, cfg, peers, proof, run, token_claim)
        report(RECOVERED, idlePid=target_pid, snapshotSha256=snapshot)
        # The settled nonce-review clear remains valid if later market data or a
        # separate live gate delays the V4 cycle check. It must not be re-latched.
        cycles, orders = verify_cycles(plan, cfg, peers, target_pid, started)
        final = witness(plan, proof)
        flat_idle(require_review=False)
        report(APPLIED, signedAt=final['at'], position=plan['position'], holdSha256=plan['holdSha256'],
               stopIdSha256=final['stopIdSha256'], snapshotSha256=snapshot, idlePid=target_pid,
               pid=plan['v4NodePid'], cycles=cycles, newOrdersAllowed=orders)


if __name__ == '__main__':
    signal.signal(signal.SIGTERM, interrupted)
    signal.signal(signal.SIGHUP, interrupted)
    try:
        main()
    except Exception as error:
        reason = str(error)
        sys.exit(reason if re.fullmatch(r'[A-Z][A-Z_0-9:]{3,125}', reason)
                 else 'IDLE_NONCE_ROOT_BLOCKED_' + type(error).__name__.upper())
