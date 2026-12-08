"""Root-only deployment of the GET-only persistent STABLE4 DD observer.
Called only after the parent verifies the exact no-order Owner goal token.
It neither issues order permits nor changes the GLOBAL HOLD.
"""
import hashlib
import json
import os
from pathlib import Path
import re
import shlex
import stat
import subprocess
import tempfile
import time

BASE = Path("/home/deploy/disdex-trading/releases")
STATE = Path("/var/lib/disdex/shared/stable4-live")
UNIT_FILE = Path("/etc/systemd/system/disdex-stable4-live-dd-writer.service")
UNIT = "disdex-stable4-live-dd-writer.service"

def require(ok, reason):
    if not ok:
        raise RuntimeError(reason)

def writer_unit(sha, *, legacy_cli=False):
    require(isinstance(sha,str) and re.fullmatch(r"[a-f0-9]{40}",sha), "DD_WRITER_SHA_INVALID")
    root = "/home/deploy/disdex-trading/releases/" + sha
    exports = ("DISDEX_RELEASE_SHA="+sha+" DISDEX_RUNTIME_COMMIT_SHA="+sha+
        " DISDEX_ACCOUNT_LOCK_PATH=/var/lib/disdex/shared/account-order.lock"+
        " DISDEX_ASTER_GLOBAL_RATE_BUDGET_PATH=/var/lib/disdex/shared/aster-rate-budget.json"+
        " DISDEX_STABLE4_DD_WRITER_KERNEL_LOCK_REQUIRED=true")
    loader = root+"/node_modules/tsx/dist/cli.mjs" if legacy_cli else "--import tsx"
    command = ("export "+exports+"; exec /usr/bin/flock --no-fork --exclusive --nonblock "+
        "/run/disdex-stable4-live-dd/writer.lock /usr/bin/node "+
        loader+" scripts/disdex-stable4-live-dd-writer.ts --daemon")
    return ("[Unit]\nDescription=STABLE4 signed GET-only cumulative DD accounting\nAfter=network-online.target\n"+
        "StartLimitIntervalSec=600\nStartLimitBurst=3\n"+
        "[Service]\nType=simple\nUser=deploy\nGroup=deploy\nWorkingDirectory="+root+"\n"+
        "EnvironmentFile=-/etc/disdex/disdex-v13d-v11eq-v96.env\n"+
        "EnvironmentFile=-/etc/disdex/disdex-v12-pengu-v2-v52.env\n"+
        "EnvironmentFile=-/etc/disdex/disdex-v12-v4.env\n"+
        "RuntimeDirectory=disdex-stable4-live-dd\nRuntimeDirectoryMode=0750\nUMask=0007\n"+
        "ExecStart=/bin/sh -ec "+shlex.quote(command)+"\nRestart=on-failure\nRestartSec=10\n"+
        "NoNewPrivileges=yes\nProtectSystem=strict\nProtectHome=read-only\nPrivateTmp=yes\n"+
        "ReadWritePaths=/var/lib/disdex/shared\n"+
        "ReadOnlyPaths=/var/lib/disdex/shared/kill-switch.json /var/lib/disdex/shared/crypto-daily-risk.json /var/lib/disdex/shared/pending-exposure.json /var/lib/disdex/shared/margin-risk\n"+
        "[Install]\nWantedBy=multi-user.target\n")

def is_writer_unit_upgrade(existing, sha, active_state, pid):
    if existing == writer_unit(sha).encode():
        return False
    require(existing == writer_unit(sha, legacy_cli=True).encode()
            and active_state == "inactive" and pid == 0,
            "DD_WRITER_RELEASE_MIGRATION_REQUIRED")
    return True

def replace_writer_unit(expected, content):
    info = UNIT_FILE.lstat()
    require(stat.S_ISREG(info.st_mode) and info.st_uid == 0 and not info.st_mode & 0o022
            and UNIT_FILE.read_bytes() == expected, "DD_WRITER_UNIT_CHANGED")
    fd, path = tempfile.mkstemp(dir=UNIT_FILE.parent)
    try:
        with os.fdopen(fd, "wb") as stream:
            os.fchmod(stream.fileno(), stat.S_IMODE(info.st_mode))
            stream.write(content)
            stream.flush()
            os.fsync(stream.fileno())
        os.replace(path, UNIT_FILE)
    finally:
        Path(path).unlink(missing_ok=True)

def validate_writer_mark(value,sha,pid,now):
    require(isinstance(value,dict) and value.get("schema")=="stable4-cumulative-dd-ledger/v1","DD_WRITER_SNAPSHOT_INVALID")
    state=value.get("state") or {};evidence=value.get("liveEvidence") or {}
    stamp=state.get("updatedAt")
    require(state.get("releaseSha")==sha and type(stamp) is int and stamp>0 and 0<=now-stamp<=120000,"DD_WRITER_MARK_STALE_OR_WRONG_SOURCE")
    require(evidence.get("source")=="SIGNED_LIVE_ACCOUNT_MTM_SINCE_BASELINE" and evidence.get("status")=="RECONCILED"
        and evidence.get("writerPid")==pid and type(pid) is int and pid>0,"DD_WRITER_NOT_RECONCILED_OR_WRONG_PID")
    return stamp

def run(*args, cwd=None):
    result=subprocess.run(list(args),cwd=cwd,capture_output=True,text=True,timeout=90,check=False)
    require(result.returncode==0,"DD_PREPARATION_COMMAND_FAILED:"+str(args[0]))
    return result.stdout

def _trusted_source(path):
    st=path.lstat()
    require(stat.S_ISREG(st.st_mode) and not path.is_symlink() and st.st_uid==0 and not st.st_mode&0o222,"DD_PREPARATION_SOURCE_UNSAFE")
    return path.read_bytes()

def observe_writer(sha, pid):
    require(pid > 0, "DD_WRITER_PID_MISSING")
    restarts = run("/usr/bin/systemctl", "show", UNIT, "--property=NRestarts", "--value").strip()
    stamps = []
    deadline = time.monotonic() + 100
    while time.monotonic() < deadline and len(stamps) < 3:
        require(run("/usr/bin/systemctl", "show", UNIT, "--property=MainPID", "--value").strip() == str(pid),
                "DD_WRITER_PID_CHANGED")
        require(run("/usr/bin/systemctl", "show", UNIT, "--property=NRestarts", "--value").strip() == restarts,
                "DD_WRITER_RESTART_COUNT_CHANGED")
        try:
            value = json.loads((STATE / "dd-ledger.json").read_text())
            stamp = validate_writer_mark(value, sha, pid, int(time.time() * 1000))
            if not stamps or stamp > stamps[-1]:
                stamps.append(stamp)
        except (FileNotFoundError, RuntimeError):
            stamps = []
        if len(stamps) < 3:
            time.sleep(2)
    require(len(stamps) == 3, "DD_WRITER_THREE_REAL_OBSERVATIONS_REQUIRED")
    return int(restarts), stamps


def preserve_running_writer(existing, target, goal_id, pid):
    directory = run("/usr/bin/systemctl", "show", UNIT, "--property=WorkingDirectory", "--value").strip()
    sha = Path(directory).name
    require(re.fullmatch(r"[a-f0-9]{40}", sha) and sha != target
            and directory == str(BASE / sha) and existing == writer_unit(sha).encode(),
            "DD_WRITER_RELEASE_MIGRATION_REQUIRED")
    restarts, stamps = observe_writer(sha, pid)
    for runner in sorted(DD_RUNNERS):
        bind_live_dd_source(target, runner, goal_id)
    return {"status":"STABLE4_LIVE_DD_ACCOUNTING_PREPARED_NOT_ORDER_AUTHORITY",
            "targetSha":target, "writerSourceSha":sha, "writerPid":pid, "nRestarts":restarts,
            "processingTimes":stamps, "ordersEnabled":False, "ordersSent":0,
            "cancelsSent":0, "positionChangesSent":0}


def read_current_writer_unit():
    st=UNIT_FILE.lstat()
    require(stat.S_ISREG(st.st_mode) and st.st_uid==0 and not st.st_mode&0o022,
            "DD_WRITER_RELEASE_MIGRATION_REQUIRED")
    return UNIT_FILE.read_bytes()


def enable_observed_writer(target,pid):
    """Persist the proven read-only observer without starting another process."""
    require(pid>0 and read_current_writer_unit()==writer_unit(target).encode()
            and run("/usr/bin/systemctl","show",UNIT,"--property=MainPID","--value").strip()==str(pid)
            and not run("/usr/bin/systemctl","show",UNIT,"--property=DropInPaths","--value").strip(),
            "DD_WRITER_BOOT_IDENTITY_CHANGED")
    run("/usr/bin/systemctl","enable",UNIT)
    require(run("/usr/bin/systemctl","is-enabled",UNIT).strip()=="enabled",
            "DD_WRITER_BOOT_ENABLE_FAILED")


def restore_existing_live_accounting(target,goal_id):
    """Resume only the established GET-only accounting generation."""
    require(read_current_writer_unit()==writer_unit(target).encode(),"DD_RESTORE_UNIT_MISMATCH")
    baseline_path=Path("/etc/disdex/stable4-live-dd-baseline.json")
    before=_trusted_source(baseline_path)
    baseline=json.loads(before)
    require(baseline.get("schema")=="stable4-live-baseline/v1" and baseline.get("releaseSha")==target
            and baseline.get("ownerGoalId")==goal_id and type(baseline.get("atMs")) is int,
            "DD_RESTORE_BASELINE_MISMATCH")
    ledger_path=STATE/"dd-ledger.json"
    metadata=ledger_path.lstat()
    require(stat.S_ISREG(metadata.st_mode) and metadata.st_uid in (0,1000) and not metadata.st_mode&0o007
            and 0<metadata.st_size<8_000_000,"DD_BINDING_LEDGER_UNTRUSTED")
    ledger=json.loads(ledger_path.read_bytes())
    require(ledger.get("schema")=="stable4-cumulative-dd-ledger/v1"
            and ledger.get("state",{}).get("releaseSha")==target
            and ledger.get("liveEvidence",{}).get("baselineAt")==baseline["atMs"],
            "DD_RESTORE_LEDGER_MISMATCH")
    require(run("/usr/bin/systemctl","show",UNIT,"--property=WorkingDirectory","--value").strip()==str(BASE/target)
            and not run("/usr/bin/systemctl","show",UNIT,"--property=DropInPaths","--value").strip(),
            "DD_WRITER_BOOT_IDENTITY_CHANGED")
    run("/usr/bin/systemctl","start",UNIT)
    pid=int(run("/usr/bin/systemctl","show",UNIT,"--property=MainPID","--value").strip())
    restarts,stamps=observe_writer(target,pid)
    require(_trusted_source(baseline_path)==before,"DD_RESTORE_BASELINE_CHANGED")
    enable_observed_writer(target,pid)
    return {"status":"STABLE4_EXISTING_DD_ACCOUNTING_RESTORED","targetSha":target,"writerPid":pid,
            "nRestarts":restarts,"processingTimes":stamps,"bootEnabled":True,"ordersEnabled":False,
            "ordersSent":0,"cancelsSent":0,"positionChangesSent":0}


def prepare_live_accounting(target,goal_id,hold_digest):
    require(os.geteuid()==0,"DD_PREPARATION_ROOT_REQUIRED")
    require(re.fullmatch(r"[a-f0-9]{40}",target) and re.fullmatch(r"[a-f0-9-]{36}",goal_id)
        and re.fullmatch(r"[a-f0-9]{64}",hold_digest),"DD_PREPARATION_IDENTITY_INVALID")
    release=BASE/target
    require(release.is_dir() and not release.is_symlink(),"DD_PREPARATION_RELEASE_MISSING")
    manifest=json.loads(_trusted_source(release/"docs/production/STABLE4_DD30_INTEGRATED_SOURCE_MANIFEST_20261123.json"))
    for rel in ("lib/aster-v3-client.ts","lib/aster-shared-nonce.ts","lib/stable4-live-accounting.ts",
        "lib/stable4-live-preorder-dd.ts","lib/stable4-live-dd-writer.ts","lib/stable4-live-dd-baseline.ts",
        "scripts/disdex-stable4-live-dd-baseline.ts","scripts/disdex-stable4-live-dd-writer.ts"):
        raw=_trusted_source(release/rel)
        require(hashlib.sha256(raw.replace(b"\r\n",b"\n")).hexdigest()==manifest["sourceSha256"].get(rel),"DD_PREPARATION_SOURCE_DIGEST_MISMATCH:"+rel)
    content=writer_unit(target).encode()
    previous_unit = None
    if UNIT_FILE.exists() or UNIT_FILE.is_symlink():
        existing = read_current_writer_unit()
        if existing != content:
            active = run("/usr/bin/systemctl","show",UNIT,"--property=ActiveState","--value").strip()
            pid = int(run("/usr/bin/systemctl","show",UNIT,"--property=MainPID","--value").strip())
            if active == "active" and pid > 0:
                return preserve_running_writer(existing, target, goal_id, pid)
            if is_writer_unit_upgrade(existing, target, active, pid):
                previous_unit = existing
    STATE.mkdir(mode=0o770,parents=False,exist_ok=True)
    st=STATE.lstat()
    require(stat.S_ISDIR(st.st_mode) and not STATE.is_symlink() and st.st_uid in (0,1000) and not st.st_mode&2,"DD_WRITER_STATE_DIRECTORY_UNSAFE")
    os.chown(STATE,1000,1000);os.chmod(STATE,0o770)
    nonce=STATE.parent/"aster-signer-nonces"
    nonce.mkdir(mode=0o770,exist_ok=True)
    st=nonce.lstat()
    require(stat.S_ISDIR(st.st_mode) and not nonce.is_symlink() and st.st_uid in (0,1000) and not st.st_mode&2,"DD_NONCE_DIRECTORY_UNSAFE")
    os.chown(nonce,1000,1000);os.chmod(nonce,0o770)
    script=("set -ae; for f in /etc/disdex/disdex-v13d-v11eq-v96.env "+
        "/etc/disdex/disdex-v12-pengu-v2-v52.env /etc/disdex/disdex-v12-v4.env; do . \"$f\"; done; set +a; "+
        "export DISDEX_RELEASE_SHA="+target+" DISDEX_OWNER_GOAL_ID="+goal_id+
        " DISDEX_STABLE4_EXPECTED_HOLD_SHA256="+hold_digest+
        " DISDEX_ACCOUNT_LOCK_PATH=/var/lib/disdex/shared/account-order.lock"+
        " DISDEX_ASTER_GLOBAL_RATE_BUDGET_PATH=/var/lib/disdex/shared/aster-rate-budget.json; "+
        "exec /usr/bin/node "+str(release/"node_modules/tsx/dist/cli.mjs")+" scripts/disdex-stable4-live-dd-baseline.ts")
    run("/bin/bash","-ec",script,cwd=release)
    created=False
    if not UNIT_FILE.exists():
        fd=os.open(UNIT_FILE,os.O_WRONLY|os.O_CREAT|os.O_EXCL|os.O_NOFOLLOW,0o644)
        try:os.write(fd,content);os.fsync(fd)
        finally:os.close(fd)
        created=True
    migrated = False
    try:
        if previous_unit is not None:
            active = run("/usr/bin/systemctl","show",UNIT,"--property=ActiveState","--value").strip()
            pid = int(run("/usr/bin/systemctl","show",UNIT,"--property=MainPID","--value").strip())
            is_writer_unit_upgrade(previous_unit, target, active, pid)
            replace_writer_unit(previous_unit, content)
            migrated = True
        run("/usr/bin/systemctl","daemon-reload")
        run("/usr/bin/systemctl","start",UNIT)
        pid=int(run("/usr/bin/systemctl","show",UNIT,"--property=MainPID","--value").strip() or "0")
        restarts, stamps = observe_writer(target, pid)
    except Exception:
        if created or migrated:
            run("/usr/bin/systemctl","stop",UNIT)
        if migrated:
            replace_writer_unit(content, previous_unit)
            run("/usr/bin/systemctl","daemon-reload")
        # Preserve every baseline/book/peak. A retry never resets accounting.
        raise
    enable_observed_writer(target,pid)
    return {"status":"STABLE4_LIVE_DD_ACCOUNTING_PREPARED_NOT_ORDER_AUTHORITY","targetSha":target,
        "writerPid":pid,"nRestarts":restarts,"processingTimes":stamps,"bootEnabled":True,
        "ordersEnabled":False,"ordersSent":0,"cancelsSent":0,"positionChangesSent":0}

DD_RUNNERS = frozenset({"V4","Q102","PENGU","FET","IDLE","HYPE","V52"})
DD_BINDING_ROOT = Path("/etc/disdex/stable4-live-dd-bindings")


def bind_live_dd_source(target,runner,goal_id):
    """Called by an authenticated Root release transaction; never resets DD or grants orders."""
    require(os.geteuid()==0,"DD_BINDING_ROOT_REQUIRED")
    require(runner in DD_RUNNERS and re.fullmatch(r"[a-f0-9]{40}",target)
        and re.fullmatch(r"[a-f0-9]{8}-[a-f0-9]{4}-[a-f0-9]{4}-[a-f0-9]{4}-[a-f0-9]{12}",goal_id),
        "DD_BINDING_IDENTITY_INVALID")
    release=BASE/target
    manifest=json.loads(_trusted_source(release/"docs/production/STABLE4_DD30_INTEGRATED_SOURCE_MANIFEST_20261123.json"))
    for rel in ("lib/stable4-live-preorder-dd.ts","lib/stable4-live-dd-source-binding.ts","lib/aster-v3-client.ts"):
        raw=_trusted_source(release/rel)
        require(hashlib.sha256(raw.replace(b"\r\n",b"\n")).hexdigest()==manifest["sourceSha256"].get(rel),
                "DD_BINDING_RUNTIME_SOURCE_MISMATCH")
    ledger_path=STATE/"dd-ledger.json"
    st=ledger_path.lstat()
    require(stat.S_ISREG(st.st_mode) and not ledger_path.is_symlink() and st.st_uid in (0,1000)
            and not st.st_mode&0o007 and st.st_size<8_000_000,"DD_BINDING_LEDGER_UNTRUSTED")
    snapshot=json.loads(ledger_path.read_bytes())
    state=snapshot.get("state") or {};evidence=snapshot.get("liveEvidence") or {}
    accounting=state.get("releaseSha")
    require(isinstance(accounting,str) and re.fullmatch(r"[a-f0-9]{40}",accounting),"DD_BINDING_ACCOUNTING_SOURCE_INVALID")
    baseline=json.loads(_trusted_source(Path("/etc/disdex/stable4-live-dd-baseline.json")))
    require(baseline.get("schema")=="stable4-live-baseline/v1" and baseline.get("releaseSha")==accounting
            and baseline.get("atMs")==evidence.get("baselineAt"),"DD_BINDING_BASELINE_MISMATCH")
    pid=int(run("/usr/bin/systemctl","show",UNIT,"--property=MainPID","--value").strip() or "0")
    require(run("/usr/bin/systemctl","show",UNIT,"--property=WorkingDirectory","--value").strip()==str(BASE/accounting),
            "DD_BINDING_WRITER_RUNTIME_MISMATCH")
    now=int(time.time()*1000)
    validate_writer_mark(snapshot,accounting,pid,now)
    path=DD_BINDING_ROOT/runner/(target+".json")
    expected={"schema":"stable4-live-dd-source-binding/v1","runner":runner,"runtimeSha":target,
        "accountingSourceSha":accounting,"baselineAt":baseline["atMs"],"ownerGoalId":goal_id,
        "issuedAt":now,"orderAuthority":False,"resetsAccounting":False}
    if path.exists() or path.is_symlink():
        existing=json.loads(_trusted_source(path))
        require(set(existing)==set(expected) and all(existing[k]==v for k,v in expected.items() if k!="issuedAt")
                and type(existing["issuedAt"]) is int and baseline["atMs"]<=existing["issuedAt"]<=now,
                "DD_BINDING_EXISTING_CONTRACT_MISMATCH")
        return {"status":"EXISTING_DD_BINDING_PRESERVED","orderAuthority":False,"resetsAccounting":False}
    for directory in (DD_BINDING_ROOT,path.parent):
        if directory.exists() or directory.is_symlink():
            meta=directory.lstat()
            require(stat.S_ISDIR(meta.st_mode) and not directory.is_symlink() and meta.st_uid==0
                    and not meta.st_mode&0o022,"DD_BINDING_PARENT_UNSAFE")
        else:
            directory.mkdir(mode=0o755)
            os.chown(directory,0,0)
    import secrets
    temporary=path.with_name("."+path.name+"."+secrets.token_hex(12))
    try:
        fd=os.open(temporary,os.O_WRONLY|os.O_CREAT|os.O_EXCL|os.O_NOFOLLOW,0o444)
        try:
            os.fchown(fd,0,0);os.fchmod(fd,0o444)
            raw=(json.dumps(expected,sort_keys=True,separators=(",",":"))+"\n").encode()
            require(os.write(fd,raw)==len(raw),"DD_BINDING_SHORT_WRITE");os.fsync(fd)
        finally:os.close(fd)
        os.link(temporary,path,follow_symlinks=False)
        directory_fd=os.open(path.parent,os.O_RDONLY|os.O_DIRECTORY)
        try:os.fsync(directory_fd)
        finally:os.close(directory_fd)
    finally:
        if temporary.exists():temporary.unlink()
    return {"status":"DD_SOURCE_BINDING_CREATED","runner":runner,"runtimeSha":target,
            "accountingSourceSha":accounting,"baselineAt":baseline["atMs"],
            "orderAuthority":False,"resetsAccounting":False}
