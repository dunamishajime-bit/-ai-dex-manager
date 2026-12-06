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
import time

BASE = Path("/home/deploy/disdex-trading/releases")
STATE = Path("/var/lib/disdex/shared/stable4-live")
UNIT_FILE = Path("/etc/systemd/system/disdex-stable4-live-dd-writer.service")
UNIT = "disdex-stable4-live-dd-writer.service"

def require(ok, reason):
    if not ok:
        raise RuntimeError(reason)

def writer_unit(sha):
    require(isinstance(sha,str) and re.fullmatch(r"[a-f0-9]{40}",sha), "DD_WRITER_SHA_INVALID")
    root = "/home/deploy/disdex-trading/releases/" + sha
    exports = ("DISDEX_RELEASE_SHA="+sha+" DISDEX_RUNTIME_COMMIT_SHA="+sha+
        " DISDEX_ACCOUNT_LOCK_PATH=/var/lib/disdex/shared/account-order.lock"+
        " DISDEX_ASTER_GLOBAL_RATE_BUDGET_PATH=/var/lib/disdex/shared/aster-rate-budget.json"+
        " DISDEX_STABLE4_DD_WRITER_KERNEL_LOCK_REQUIRED=true")
    command = ("export "+exports+"; exec /usr/bin/flock --no-fork --exclusive --nonblock "+
        "/run/disdex-stable4-live-dd/writer.lock /usr/bin/node "+
        root+"/node_modules/tsx/dist/cli.mjs scripts/disdex-stable4-live-dd-writer.ts --daemon")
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
    if UNIT_FILE.exists() or UNIT_FILE.is_symlink():
        st=UNIT_FILE.lstat()
        require(stat.S_ISREG(st.st_mode) and st.st_uid==0 and not st.st_mode&0o022
            and UNIT_FILE.read_bytes()==content,"DD_WRITER_RELEASE_MIGRATION_REQUIRED")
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
    run("/usr/bin/systemctl","daemon-reload")
    try:
        run("/usr/bin/systemctl","start",UNIT)
        pid=int(run("/usr/bin/systemctl","show",UNIT,"--property=MainPID","--value").strip() or "0")
        require(pid>0,"DD_WRITER_PID_MISSING")
        restarts=run("/usr/bin/systemctl","show",UNIT,"--property=NRestarts","--value").strip()
        stamps=[];deadline=time.monotonic()+100
        while time.monotonic()<deadline and len(stamps)<3:
            require(run("/usr/bin/systemctl","show",UNIT,"--property=MainPID","--value").strip()==str(pid),"DD_WRITER_PID_CHANGED")
            require(run("/usr/bin/systemctl","show",UNIT,"--property=NRestarts","--value").strip()==restarts,"DD_WRITER_RESTART_COUNT_CHANGED")
            try:
                value=json.loads((STATE/"dd-ledger.json").read_text())
                stamp=validate_writer_mark(value,target,pid,int(time.time()*1000))
                if not stamps or stamp>stamps[-1]:stamps.append(stamp)
            except (FileNotFoundError,RuntimeError):
                stamps=[]
            if len(stamps)<3:time.sleep(2)
        require(len(stamps)==3,"DD_WRITER_THREE_REAL_OBSERVATIONS_REQUIRED")
        return {"status":"STABLE4_LIVE_DD_ACCOUNTING_PREPARED_NOT_ORDER_AUTHORITY","targetSha":target,
            "writerPid":pid,"nRestarts":int(restarts),"processingTimes":stamps,"ordersEnabled":False,"ordersSent":0,"cancelsSent":0,"positionChangesSent":0}
    except Exception:
        if created:
            subprocess.run(["/usr/bin/systemctl","stop",UNIT],capture_output=True,timeout=45,check=False)
        # Preserve every baseline/book/peak. A retry never resets accounting.
        raise
