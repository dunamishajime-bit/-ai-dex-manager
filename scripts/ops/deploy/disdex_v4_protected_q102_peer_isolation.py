"""A single reviewed mount change. No trade adapter or permit issuance."""
from pathlib import Path
from copy import deepcopy
import time

import disdex_runner_scoped_order_enable as gate
import disdex_q102_protected_stop_cutover as q
import disdex_stable4_pinned_boot_restore as boot
from disdex_aster_capacity_account_lease import account_lease
from disdex_aster_capacity_config_packet import immutable_bytes
from disdex_aster_capacity_recovery_files import capture_known_files, read_known_file, restore_known_files, restore_one

V = "isolate-v4"
Q = "isolate-q102"
RV = "renew-isolated-v4"
RQ = "renew-isolated-pair"
V_HEAD = "86a45bdd78fc77ea2245ea7ce8be42e38b8ce71b"
Q_HEAD = "1761e62b6e9eed8535129930b008915826fa48a6"
V_SHA = "1556da3fb6a58f64fbfce363f0acde5a55b0d3bd205dc5c9f239e32fb7fdf5de"
Q_SHA = "37a244ec8d58ed34a86e5b2ceae026ffecfd4d3f50f4d8feb76610710b8d56b7"
V_BOOT = "401cdd15ea81589ab97fa183703d1771a4d5e0e3e8962ee02891882e735ae1e3"
Q_BOOT = "2e557dfa2adeee6e201b9a0d0ec57abe45dafc7a28984b9d235b029a60830af3"
LEASE_SHA = "8837be0a553513ad03bfd748e6a9a9e34e42fc4a0af7eccd9d4bc72bde7eaafe"
V_OLD = "def35790971652cada45df20ce7ec4905977add975eee0bdfaf86fd864765936"
Q_OLD = "fff930509f6c010d40e82b0175a8b8c5b280ec18fbb336dbc252f32b58a61976"


def plan(v, phase):
    guard = v.expected_plan(v.RENEW)
    gate.require(phase in (V, Q, RV, RQ), "PEER_PHASE")
    guard.update(phase=phase, oldLeaseSha256=LEASE_SHA, bootPlanSha256={
        V: v.RECHECK_BOOT, Q: V_BOOT, RV: V_BOOT, RQ: Q_BOOT}[phase],
        engineSha256=v.RECHECK_SHA if phase == V else V_SHA,
        q102PatchSha256=Q_SHA if phase == RQ else q.PATCH_SHA)
    if phase in (V, Q):
        primary = phase == V
        guard.update(ordersEnabled=True, allowRestart=True, scope=v.SCOPE if primary else q.Q102,
                     runtimeSha=v.SHA if primary else q.Q102_SHA,
                     patchCandidateSha=V_HEAD if primary else Q_HEAD, patchSha256=V_SHA if primary else Q_SHA,
                     successorBootSha256=V_BOOT if primary else Q_BOOT)
    return guard


def layout(v, phase, config):
    """Derive the replacement before authorizing; retain every other bind and hash."""
    gate.require(phase in (V, Q), "PEER_WRONG_ACTION")
    if phase == V:
        o = v.overlay_contract(v.RECHECK)
        unit, target, drop, folder, name, old_sha = (v.UNIT, o["target"], o["dropin"],
            v.ARTIFACTS / V_OLD, "v12-v4-runner-engine.ts.src", v.RECHECK_SHA)
    else:
        unit, target, drop, folder, name, old_sha = (q.UNIT, q.TARGET, q.DROPIN,
            q.ARTIFACTS / Q_OLD, "runner.ts", q.PATCH_SHA)
    contract = plan(v, phase)
    new_sha = contract["patchSha256"]
    new_dir = folder.parent / new_sha
    module, checks = new_dir / name, new_dir / "sha256sums"
    old = immutable_bytes(drop, 0o444)
    sums = immutable_bytes(folder / "sha256sums", 0o444)
    old_anchor = f"{folder}/{name}:{target}\n".encode()
    gate.require(q.bind_target(unit, target) == folder / name
                 and gate.sha256(immutable_bytes(folder / name, 0o444)) == old_sha
                 and old.count(old_anchor) == old.count(f"--check {folder}/sha256sums\n".encode()) == 1
                 and old.count(bytes(folder)) == 2 and sums.count(bytes(folder)) == 1
                 and sums.count(old_sha.encode()) == 1, "PEER_PREDECESSOR_MISMATCH")
    replacement = old.replace(bytes(folder), bytes(new_dir))
    sums = sums.replace(bytes(folder), bytes(new_dir)).replace(old_sha.encode(), new_sha.encode())
    after = deepcopy(config)
    artifacts = next(r for r in after["runners"] if r["scope"] == contract["scope"])["artifacts"]
    pins = [pair for pair in artifacts if pair[0] == str(drop)]
    gate.require(len(pins) == 1 and pins[0][1] == gate.sha256(old), "PEER_DROPIN_MISMATCH")
    pins[0][1] = gate.sha256(replacement)
    artifacts.extend([[str(module), new_sha], [str(checks), gate.sha256(sums)]])
    encoded = gate.canonical(after)
    gate.require(gate.sha256(encoded) == contract["successorBootSha256"], "PEER_SUCCESSOR_CHANGED")
    return unit, target, module, sums, drop, old, replacement, after, encoded


def ready(v, args, config, identity, lease):
    gate.require(identity == v.running_identity(config) and read_known_file(v.LEASE, 0) == lease
                 and read_known_file(q.CURRENT, 0)[0]['sha256'] == q.CURRENT_SHA, "PEER_STATE_CHANGED")
    gate.require(boot.sysctl("is-active", "disdex-runner-watchdog.timer") == "active", "PEER_WATCHDOG")
    gate.require(all(identity[x][3] == "0" for x in (v.SCOPE, q.Q102)), "PEER_RESTARTED")


def check_book(v, book, config):
    v.pending_current()
    protection, ledger = q.account_proof(book, config)
    gate.require(protection[-2:] == (0, "NEW") and type(protection[1]) is int
                 and 0 < protection[1] <= boot.now(), "PEER_STOP_IN_TRANSITION")
    local = v.v4_local_digest()
    gate._validate_live_dd_observer(v.SHA, "V4")
    v.pending_current()
    book.assert_held()
    return protection, ledger, local


def unchanged_peers(v, states, identity, scope):
    for key, expected in identity.items():
        if key == scope:
            continue
        s = boot.run_state(v.BROKER) if key == "broker" else states[key]
        gate.require(q.scope_identity(s) + (s["ExecMainStartTimestampMonotonic"], s.get("OrderPermitCurrent"))
                     == expected, "PEER_PROCESS_CHANGED")


def switch(v, args, config, raw, patch, book, identity, lease, before, files):
    contract = plan(v, args.phase)
    unit, target, mod, sums, drop, old, replacement, after, encoded = files
    scope = contract["scope"]
    directory = mod.parent
    gate.trusted_dir(directory.parent)
    directory.mkdir(mode=0o755)
    gate.trusted_dir(directory)
    gate.install_exact(mod, patch)
    gate.install_exact(directory / "sha256sums", sums)
    paths = (drop, q.BOOT)
    prev = {p: read_known_file(p, 0) for p in paths}
    gate.require(prev[drop][1] == old and prev[q.BOOT][1] == raw, "PEER_CAS_CHANGED")
    expected = {p: {**prev[p][0], "sha256": gate.sha256(data)}
                for p, data in ((drop, replacement), (q.BOOT, encoded))}
    v.BACKUPS.mkdir(mode=0o700, exist_ok=True)
    gate.trusted_dir(v.BACKUPS, 0o700)
    snapshot = v.BACKUPS / args.run
    manifest = capture_known_files(snapshot, paths, 0)
    ready(v, args, config, identity, lease)
    gate.require(check_book(v, book, config) == before, "PEER_ACCOUNT_CHANGED")
    gate.require(q.scope_identity(boot.run_state(unit)) == identity[scope][:5], "PEER_STOP_TARGET_CHANGED")
    boot.sysctl("stop", unit)
    q.stopped(unit)
    try:
        unchanged_peers(v, boot.inspect_units(config), identity, scope)
        gate.require(check_book(v, book, config) == before, "PEER_EXPOSURE_CHANGED")
        for p, data in ((drop, replacement), (q.BOOT, encoded)):
            gate.require(read_known_file(p, 0) == prev[p], "PEER_FILE_CHANGED")
            restore_one(p, data, prev[p][0])
        boot.sysctl("daemon-reload")
        gate.require(q.bind_target(unit, target) == mod, "PEER_BIND_NOT_APPLIED")
        unchanged_peers(v, boot.inspect_units(after), identity, scope)
        gate.require(read_known_file(v.LEASE, 0) == lease, "PEER_LEASE_CHANGED")
        book.assert_held()
        started = boot.now()
        boot.sysctl("start", unit)
        states = v.verify_units(after, require_stopped=False)
        unchanged_peers(v, states, identity, scope)
        state = states[scope]
        pid = int(state["MainPID"])
        gate.require(pid > 0 and str(pid) != identity[scope][2] and state["ActiveState"] == "active"
                     and state["SubState"] == "running" and state["NRestarts"] == "0"
                     and gate.sha256((Path("/proc") / str(pid) / "root" / target.relative_to("/")).read_bytes())
                     == contract["patchSha256"] and check_book(v, book, after) == before, "PEER_START_CHANGED")
        return pid, started, after
    except BaseException:
        # No ledger, permit or venue write. Only restore the two configuration files
        # if the protected account and non-target units can still be proven unchanged.
        book.assert_held()
        boot.sysctl("stop", unit)
        q.stopped(unit)
        gate.require(check_book(v, book, config) == before, "PEER_ROLLBACK_ACCOUNT_CHANGED")
        restore_known_files(snapshot, paths, manifest, expected, 0)
        boot.sysctl("daemon-reload")
        unchanged_peers(v, boot.inspect_units(config), identity, scope)
        gate.require(read_known_file(v.LEASE, 0) == lease and check_book(v, book, config) == before,
                     "PEER_ROLLBACK_UNSAFE")
        boot.sysctl("start", unit)
        restored = v.verify_units(config, require_stopped=False)
        unchanged_peers(v, restored, identity, scope)
        gate.require(restored[scope]["ActiveState"] == "active" and check_book(v, book, config) == before,
                     "PEER_ROLLBACK_UNCONFIRMED")
        raise


def execute(v, args, config, raw, patch, digest):
    contract = plan(v, args.phase)
    gate.require(args.phase in (V, Q) and gate.sha256(raw) == contract["bootPlanSha256"]
                 and gate.sha256(patch) == contract["patchSha256"], "PEER_INPUT_CHANGED")
    lease, old, cert_end = v.lease_and_certificate()
    gate.require(lease[0]["sha256"] == LEASE_SHA and old["expiresAt"] > boot.now()//1000 + 1200
                 and cert_end > old["expiresAt"] and old["scopedHold"]["runnerPlanSha256"] == v.CHILD
                 and old["scopedHold"]["bundlePlanSha256"] == v.BUNDLE, "PEER_LEASE_UNAVAILABLE")
    v.check_commit(old)
    v.check_live_authority()
    gate._wait_for_live_dd_observer(v.SHA, "V4")
    identity = v.running_identity(config)
    files = layout(v, args.phase, config)
    gate.require(not files[2].parent.exists() and not files[2].parent.is_symlink(), "PEER_STAGE_EXISTS")
    with account_lease(v.SHA, args.run) as book:
        try:
            ready(v, args, config, identity, lease)
            before = check_book(v, book, config)
            ready(v, args, config, identity, lease)
            if args.mode == "preflight":
                return dict(status="V4_Q102_PROTECTED_PREFLIGHT_PASS", phase=args.phase, **q.COUNTS)
            v.authorize(args, digest)
            pid, started, after = switch(v, args, config, raw, patch, book, identity, lease, before, files)
        finally:
            book.release()
    # After unlocking, do not stop or overwrite a runner if a real execution intervenes.
    scope = contract["scope"]
    row = next(r for r in after["runners"] if r["scope"] == scope)
    times = []
    deadline = time.monotonic() + 390
    while time.monotonic() < deadline:
        s = boot.run_state(files[0])
        gate.require(s["ActiveState"] == "active" and int(s["MainPID"]) == pid
                     and s["NRestarts"] == "0", "PEER_SUCCESSOR_EXITED")
        captured = {}
        at = boot.tick_at(row, pid, started, capture=captured)
        t = captured.get(scope, {})
        if at and accepted(v, scope, t) and (not times or times[-1] < at):
            times.append(at)
        if len(times) >= boot.MINIMUM_TICKS[scope]:
            v.check_commit(old)
            v.check_live_authority()
            with account_lease(v.SHA, args.run) as book:
                try:
                    gate.require(check_book(v, book, after)[0] == before[0], "PEER_POSTSTART_EXPOSURE_CHANGED")
                    latest = v.running_identity(after)
                    gate.require(all(latest[k] == x for k, x in identity.items() if k != scope)
                                 and int(latest[scope][2]) == pid and latest[scope][3] == "0"
                                 and read_known_file(v.LEASE, 0) == lease, "PEER_POSTSTART_CHANGED")
                finally:
                    book.release()
            return dict(status="V4_Q102_RESTORE_CYCLES_PASS", phase=args.phase,
                        bootSha256=contract["successorBootSha256"], pid=pid, tickTimes=times, **q.COUNTS)
        time.sleep(5)
    raise RuntimeError("PEER_INSTALLED_TICKS_UNCONFIRMED")


def accepted(v, scope, tick):
    if scope == v.SCOPE:
        return tick.get("status") == "observing" and tick.get("reason") in (
            "NO_NATIVE_ENTRY_CANDIDATES", "NO_FRESH_NON_DUPLICATE_CANDIDATE", "NO_ACTION")
    return (scope == q.Q102 and tick.get("status") == "held"
            and tick.get("reason") == "QUALITY102_CAUSAL_V1_POSITION_HELD")
