"""Restore the established DD generation with the separately staged, signed writer code."""

import hashlib
import json
import os
from pathlib import Path
import re
import stat
import subprocess
import tempfile
import time

from disdex_stable4_live_dd_prepare import (
    BASE, UNIT, STATE, observe_writer, read_current_writer_unit,
    replace_writer_unit, require, run, writer_unit,
)

BASELINE = Path("/etc/disdex/stable4-live-dd-baseline.json")
PROOF = Path("/etc/disdex/stable4-dd-owner-manual-close.json")
HOLD = Path("/var/lib/disdex/shared/kill-switch.json")
RECOVERY = Path("/var/lib/disdex/unified-deploy/dd-writer-repair")
ACCOUNTING_SOURCE = "2609d22c25e20ea048eb6eca5be477c88597ff9c"
RUNTIME = "7a7a0e89155fa8dc3cf6164d4f1d7b610d148221"
BASELINE_HASH = "b1946a0bc7b17c8376cc1a012d990a7b99608703c710d4b599374741d46b6b35"
PREVIOUS_UNIT_HASH = "58f63758dedc434b608e0d5e1294724c8c3b1f6e35c5b2f87d59c8dec671112f"
CLOSE_RUN = "48431834374"
FILL_HASH = "0e38871031122bf37c9fc53c8da45cb541c35ddaa59d22666d3b3163b29d7a28"

PROBE = r"""
import {createHash} from "node:crypto";
import {readFileSync} from "node:fs";
import {AsterV3Client} from "./lib/aster-v3-client";
import {readStable4DdWallet} from "./lib/stable4-live-dd-baseline";
import {reconcileStable4LiveMark,exactVenueId} from "./lib/stable4-live-accounting";
import {verifyStable4ManualClose} from "./lib/stable4-live-manual-close";

async function verify(){
 const [fillHash,closeRun]=process.argv.slice(1);
 const read=(p)=>JSON.parse(readFileSync(p,"utf8"));
 const baseline=read("/etc/disdex/stable4-live-dd-baseline.json");
 const book=read("/var/lib/disdex/shared/stable4-live/private-book.json");
 const v4=read("/var/lib/disdex/v12-v4/orders.json");
 const closed=v4.state.legs["AAVEUSDT:REC_Y03_REV_D0_T36:SHORT:1796846400000"];
 if (!closed || closed.status!=="CLOSED" || closed.qty!==0 || !v4.state.journal.some(e=>
    e.type==="EXIT_FILL" && e.id===closed.id && e.actualFillTs===1796857387800)) throw Error("CLOSE_JOURNAL_NOT_VERIFIED");
 const allowed=new Set(["time","balance","positionRisk","openOrders","order","userTrades","income"]);
 const fetchImpl=(input,init)=>{
  const u=new URL(input instanceof Request?input.url:String(input));
  if ((init?.method??"GET")!=="GET" || init?.body || u.origin!=="https://fapi.asterdex.com" ||
      !u.pathname.startsWith("/fapi/v3/") || !allowed.has(u.pathname.slice(9))) throw Error("GET_ONLY");
  return fetch(input,{...init,redirect:"error"});
 };
 const c=new AsterV3Client({fetchImpl,userAddress:process.env.ASTER_USER_ADDRESS,privateKey:process.env.ASTER_API_PRIVATE_KEY, readOnlyRateLimitMaxRetries:0});
 if (!c.hasTradingCredentials()) throw Error("SIGNED_CREDENTIALS_REQUIRED");
 const fills=Object.values(book.fills);
 const identity=(f)=>createHash("sha256").update(JSON.stringify([exactVenueId(f.id),exactVenueId(f.orderId)])).digest("hex");
 const matches=fills.filter(f=>identity(f)===fillHash);
 if (matches.length!==1 || matches[0].symbol!=="AAVEUSDT") throw Error("SIGNED_FILL_SCOPE_CHANGED");
 const [fill]=matches;
 const signed=await c.getUserTrades("AAVEUSDT",{startTime:1796857386800,endTime:1796857388800,limit:50});
 if (!Array.isArray(signed) || signed.length!==1 || identity(signed[0])!==fillHash || JSON.stringify(signed[0])!==JSON.stringify(fill))
  throw Error("MANUAL_CLOSE_FILL_CHANGED");
 const order=await c.request({method:"GET",path:"/fapi/v3/order",params:{symbol:"AAVEUSDT",orderId:exactVenueId(fill.orderId)},signed:true,ratePriority:"RECONCILIATION"});
 const proof={schema:"stable4-dd-owner-manual-close/v1",baselineAt:baseline.atMs,runner:"V4",symbol:"AAVEUSDT",
   clientOrderId:order.clientOrderId,orderId:exactVenueId(fill.orderId),fillId:exactVenueId(fill.id),
   atMs:1796857387800,side:"BUY",quantity:0.4,price:92.43,reconciliationRunId:closeRun};
 const manual=verifyStable4ManualClose(proof,order,fills);
 const positions=await c.getPositions(), pending=await c.getOpenOrders();
 if (positions.some(p=>!Number.isFinite(Number(p.positionAmt))||Number(p.positionAmt)!==0) || pending.length)
  throw Error("SIGNED_VENUE_NOT_FLAT");
 const wallet=readStable4DdWallet(await c.getBalances());
 if (wallet.retainedUsdfDust!==baseline.retainedUsdfDust) throw Error("USDF_DUST_CHANGED");
 const mark=reconcileStable4LiveMark({baseline,atMs:Date.now(),walletBalance:wallet.usdtWalletBalance,
   orders:[...Object.values(book.orders),manual],fills,income:Object.values(book.income),positions});
 process.stdout.write(JSON.stringify({proof,openPositions:mark.openPositions,ownedFills:mark.ownedFills,incomeRows:mark.incomeRows})+"\n");
}
verify().catch(error=>{
 const message=String(error?.message);
 const known=/^(?:ASTER_GLOBAL_RATE_BUDGET_[A-Z0-9_:]+|STABLE4_LIVE_[A-Z0-9_]+|CLOSE_JOURNAL_NOT_VERIFIED|SIGNED_[A-Z_]+|MANUAL_CLOSE_FILL_CHANGED|USDF_DUST_CHANGED)$/;
 process.stderr.write((known.test(message)?message:"DD_REPAIR_SIGNED_PROBE_FAILED")+"\n");
 process.exitCode=2;
});
"""


def digest(raw):
    return hashlib.sha256(raw).hexdigest()


def root_bytes(file, mode=None, *, gid=0):
    meta = file.lstat()
    require(stat.S_ISREG(meta.st_mode) and meta.st_uid == 0 and meta.st_gid == gid and not meta.st_mode & 0o022
            and (mode is None or stat.S_IMODE(meta.st_mode) == mode), "DD_REPAIR_UNTRUSTED_FILE")
    return file.read_bytes()


def writer_repair_unit():
    old = writer_unit(ACCOUNTING_SOURCE)
    script = "scripts/disdex-stable4-live-dd-writer.ts"
    require(old.count(script) == 1, "DD_REPAIR_CANONICAL_UNIT_COMMAND_CHANGED")
    return old.replace(script, (BASE / RUNTIME / script).as_posix()).replace(
        f"DISDEX_RUNTIME_COMMIT_SHA={ACCOUNTING_SOURCE}", f"DISDEX_RUNTIME_COMMIT_SHA={RUNTIME}"
    ).encode()


def verify_inputs(repair, hold_bytes):
    require(repair == {
        "schema": "disdex-dd-writer-repair/v1", "accountingSourceSha": ACCOUNTING_SOURCE,
        "writerRuntimeSha": RUNTIME, "baselineSha256": BASELINE_HASH, "priorUnitSha256": PREVIOUS_UNIT_HASH,
        "ownerCloseRunId": CLOSE_RUN, "ownerCloseFillSha256": FILL_HASH,
        "changesOrderAuthority": False, "resetsAccounting": False,
    }, "DD_REPAIR_EXACT_PLAN_REQUIRED")
    require(digest(root_bytes(BASELINE, 0o440, gid=1000)) == BASELINE_HASH,
            "DD_REPAIR_BASELINE_CHANGED")
    require(HOLD.read_bytes() == hold_bytes, "DD_REPAIR_GLOBAL_HOLD_CHANGED")
    previous = read_current_writer_unit()
    require(digest(previous) == PREVIOUS_UNIT_HASH and previous == writer_unit(ACCOUNTING_SOURCE).encode(),
            "DD_REPAIR_PREVIOUS_UNIT_CHANGED")
    require(not PROOF.exists() and not PROOF.is_symlink(), "DD_REPAIR_PROOF_ALREADY_PRESENT")
    release = BASE / RUNTIME
    require(release.resolve() == release and root_bytes(release / ".disdex-release-sha", 0o444, gid=1000).decode().strip() == RUNTIME,
            "DD_REPAIR_RUNTIME_NOT_STAGED")
    manifest = json.loads(root_bytes(release / "docs/production/STABLE4_DD30_INTEGRATED_SOURCE_MANIFEST_20261123.json", 0o444, gid=1000))
    for name in ("lib/stable4-live-accounting.ts", "lib/stable4-live-dd-writer.ts",
                 "lib/stable4-live-manual-close.ts", "scripts/disdex-stable4-live-dd-writer.ts"):
        source = release / name
        require(digest(root_bytes(source, 0o444, gid=1000)) == manifest["sourceSha256"][name],
                "DD_REPAIR_RUNTIME_SOURCE_CHANGED")
    return previous, release


def signed_witness(release):
    environment = "set -ae; for f in /etc/disdex/disdex-v13d-v11eq-v96.env /etc/disdex/disdex-v12-pengu-v2-v52.env /etc/disdex/disdex-v12-v4.env; do . \"$f\"; done; set +a; "
    environment += "export DISDEX_ASTER_GLOBAL_RATE_BUDGET_PATH=/var/lib/disdex/shared/aster-rate-budget.json; exec \"$@\""
    cmd = ["/bin/bash", "-c", environment, "readonly-dd-repair", "/usr/sbin/runuser", "-u", "deploy", "--", "/usr/bin/node",
           str(release / "node_modules/tsx/dist/cli.mjs"), "-e", PROBE, FILL_HASH, CLOSE_RUN]
    for attempt in range(3):
        result = subprocess.run(cmd, cwd=release, capture_output=True, text=True, timeout=75)
        if result.returncode == 0:
            break
        last = (result.stderr.strip().splitlines() or [""])[-1]
        wait = re.fullmatch(r"ASTER_GLOBAL_RATE_BUDGET_SATURATED:([0-9]{1,5})", last)
        if not wait or int(wait[1]) > 8000 or attempt == 2:
            code = last if re.fullmatch(r"[A-Z0-9_:]{3,140}", last) else "UNKNOWN"
            raise RuntimeError("DD_REPAIR_SIGNED_WITNESS_FAILED:" + code)
        time.sleep(0.8 + int(wait[1]) / 1000.0)
    require(len(result.stdout) < 4096, "DD_REPAIR_SIGNED_WITNESS_TOO_LARGE")
    witness = json.loads(result.stdout)
    require(witness["openPositions"] == 0 and witness["ownedFills"] >= 2 and witness["incomeRows"] >= 4,
            "DD_REPAIR_WITNESS_INCOMPLETE")
    return witness


def install_proof(proof):
    data = (json.dumps(proof, sort_keys=True, separators=(",", ":")) + "\n").encode("ascii")
    fd, path = tempfile.mkstemp(prefix=".dd-manual-close-", dir=PROOF.parent)
    try:
        with os.fdopen(fd, "wb") as stream:
            os.fchmod(stream.fileno(), 0o444)
            stream.write(data)
            stream.flush()
            os.fsync(stream.fileno())
        os.link(path, PROOF, follow_symlinks=False)
        directory = os.open(PROOF.parent, os.O_RDONLY | os.O_DIRECTORY)
        try:
            os.fsync(directory)
        finally:
            os.close(directory)
    finally:
        Path(path).unlink(missing_ok=True)
    return data


def save_previous_unit(previous, run_id):
    require(re.fullmatch(r"[0-9]{1,20}", run_id), "DD_REPAIR_INVALID_RUN_ID")
    RECOVERY.mkdir(mode=0o700, exist_ok=True)
    metadata = RECOVERY.lstat()
    require(RECOVERY.resolve() == RECOVERY and stat.S_ISDIR(metadata.st_mode) and metadata.st_uid == 0
            and stat.S_IMODE(metadata.st_mode) == 0o700, "DD_REPAIR_RECOVERY_DIRECTORY_UNSAFE")
    archive = RECOVERY / run_id
    archive.mkdir(mode=0o700)
    with (archive / "writer.service").open("xb") as stream:
        os.fchmod(stream.fileno(), 0o400)
        stream.write(previous)
        stream.flush()
        os.fsync(stream.fileno())
    for directory in (archive, RECOVERY):
        fd = os.open(directory, os.O_RDONLY | os.O_DIRECTORY)
        try:
            os.fsync(fd)
        finally:
            os.close(fd)


def repair_existing_writer(repair, hold_snapshot, run_id, *, preview=False):
    old_hold = hold_snapshot()[0]
    previous, release = verify_inputs(repair, old_hold)
    replacement = writer_repair_unit()
    before_ledger = json.loads((STATE / "dd-ledger.json").read_bytes())
    initial_id = run("/usr/bin/systemctl", "show", UNIT, "-p", "MainPID", "--value").strip()
    require(int(initial_id) > 0 and run("/usr/bin/systemctl", "is-enabled", UNIT).strip() == "enabled",
            "DD_REPAIR_PREVIOUS_WRITER_NOT_ACTIVE")
    witness = signed_witness(release)
    require(hold_snapshot()[0] == old_hold and read_current_writer_unit() == previous,
            "DD_REPAIR_POST_WITNESS_STATE_CHANGED")
    result = {"accountingSourceSha": ACCOUNTING_SOURCE, "writerRuntimeSha": RUNTIME,
              "holdSha256": digest(old_hold), "ordersEnabled": False,
              "ordersSent": 0, "cancelsSent": 0, "positionChangesSent": 0}
    if preview:
        return {**result, "status": "STABLE4_DD_WRITER_REPAIR_PREFLIGHT_PASS",
                "ownedFills": witness["ownedFills"], "incomeRows": witness["incomeRows"]}
    save_previous_unit(previous, run_id)
    proof_bytes = None
    changed = False
    try:
        run("/usr/bin/systemctl", "stop", UNIT)
        require(run("/usr/bin/systemctl", "show", UNIT, "-p", "MainPID", "--value").strip() == "0",
                "DD_REPAIR_PREVIOUS_WRITER_NOT_STOPPED")
        proof_bytes = install_proof(witness["proof"])
        replace_writer_unit(previous, replacement)
        changed = True
        run("/usr/bin/systemctl", "daemon-reload")
        run("/usr/bin/systemctl", "start", UNIT)
        pid = int(run("/usr/bin/systemctl", "show", UNIT, "-p", "MainPID", "--value").strip())
        restarts, marks = observe_writer(ACCOUNTING_SOURCE, pid)
        argv = (Path("/proc") / str(pid) / "cmdline").read_bytes().split(b"\0")
        require(str(release / "scripts/disdex-stable4-live-dd-writer.ts").encode() in argv,
                "DD_REPAIR_EFFECTIVE_RUNTIME_MISMATCH")
        current = json.loads((STATE / "dd-ledger.json").read_bytes())
        require(current["state"]["updatedAt"] > before_ledger["state"]["updatedAt"]
                and all(current["state"]["runners"][runner]["maximumDd"] >= old["maximumDd"]
                        for runner, old in before_ledger["state"]["runners"].items()), "DD_REPAIR_DD_HISTORY_REGRESSED")
        require(hold_snapshot()[0] == old_hold and digest(root_bytes(BASELINE, 0o440, gid=1000)) == BASELINE_HASH
                and read_current_writer_unit() == replacement and root_bytes(PROOF, 0o444) == proof_bytes,
                "DD_REPAIR_FINAL_INVARIANTS_CHANGED")
    except BaseException:
        run("/usr/bin/systemctl", "stop", UNIT)
        if changed:
            replace_writer_unit(replacement, previous)
        if proof_bytes is not None:
            require(root_bytes(PROOF, 0o444) == proof_bytes, "DD_REPAIR_ROLLBACK_PROOF_CHANGED")
            PROOF.unlink()
        run("/usr/bin/systemctl", "daemon-reload")
        run("/usr/bin/systemctl", "start", UNIT)
        raise
    return {**result, "status": "STABLE4_DD_WRITER_REPAIRED", "pid": pid, "restarts": restarts,
            "marks": marks, "proofSha256": digest(proof_bytes)}
