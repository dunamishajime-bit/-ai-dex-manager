"""Python transport uses the exact reviewed TS signer nonce persistence helper."""
import hashlib
import json
import os
from pathlib import Path
import re
import stat
import subprocess
import sys
import time

_NONCE_SCRIPT = "import fcntl,hashlib,json,os,stat,sys,time,uuid\ndirectory,scope,now_text,local_text,timeout_text=sys.argv[1:]\nlock_fd=None\ntry:\n now=int(now_text); prior_local=int(local_text); timeout=int(timeout_text)\n if now<=0 or timeout<1 or timeout>30000 or len(scope)!=64 or any(c not in \"0123456789abcdef\" for c in scope): raise ValueError(\"ASTER_NONCE_INPUT_INVALID\")\n parent=os.lstat(directory)\n if not stat.S_ISDIR(parent.st_mode) or stat.S_ISLNK(parent.st_mode) or parent.st_mode&2: raise ValueError(\"ASTER_NONCE_DIRECTORY_UNSAFE\")\n path=os.path.join(directory,scope+\".json\")\n lock_fd=os.open(path+\".lock\",os.O_RDWR|os.O_CREAT|os.O_NOFOLLOW,0o660)\n if not stat.S_ISREG(os.fstat(lock_fd).st_mode): raise ValueError(\"ASTER_NONCE_LOCK_UNSAFE\")\n os.fchmod(lock_fd,0o660)\n if os.geteuid()==0: os.fchown(lock_fd,parent.st_uid,parent.st_gid)\n deadline=time.monotonic()+timeout/1000\n while True:\n  try: fcntl.flock(lock_fd,fcntl.LOCK_EX|fcntl.LOCK_NB); break\n  except BlockingIOError:\n   if time.monotonic()>=deadline: raise ValueError(\"ASTER_NONCE_LOCK_BUSY\")\n   time.sleep(.003)\n previous=0\n try:\n  fd=os.open(path,os.O_RDONLY|os.O_NOFOLLOW)\n except FileNotFoundError: fd=None\n if fd is not None:\n  with os.fdopen(fd,\"r\",encoding=\"utf-8\") as f:\n   st=os.fstat(f.fileno())\n   if not stat.S_ISREG(st.st_mode) or st.st_size>4096: raise ValueError(\"ASTER_NONCE_STATE_UNSAFE\")\n   try: row=json.load(f)\n   except Exception: raise ValueError(\"ASTER_NONCE_STATE_INVALID\")\n   if not isinstance(row,dict): raise ValueError(\"ASTER_NONCE_STATE_INVALID\")\n   value=row.get(\"lastNonce\")\n   if row.get(\"schema\")!=\"disdex-aster-signer-nonce/v1\" or row.get(\"scopeSha256\")!=scope or not isinstance(value,str) or not value.isdigit() or not 1<=len(value)<=20: raise ValueError(\"ASTER_NONCE_STATE_INVALID\")\n   previous=int(value)\n nonce=max(now*1000,previous+1,prior_local+1)\n if nonce>now*1000+55000000: raise ValueError(\"ASTER_NONCE_CLOCK_SKEW\")\n temp=path+\".\"+uuid.uuid4().hex+\".tmp\"\n try:\n  fd=os.open(temp,os.O_WRONLY|os.O_CREAT|os.O_EXCL|os.O_NOFOLLOW,0o660)\n  with os.fdopen(fd,\"w\",encoding=\"utf-8\") as f:\n   os.fchmod(f.fileno(),0o660)\n   if os.geteuid()==0: os.fchown(f.fileno(),parent.st_uid,parent.st_gid)\n   json.dump({\"schema\":\"disdex-aster-signer-nonce/v1\",\"scopeSha256\":scope,\"lastNonce\":str(nonce)},f)\n   f.write(\"\\n\");f.flush();os.fsync(f.fileno())\n  os.replace(temp,path)\n  dfd=os.open(directory,os.O_RDONLY|os.O_DIRECTORY)\n  try: os.fsync(dfd)\n  finally: os.close(dfd)\n finally:\n  try: os.unlink(temp)\n  except FileNotFoundError: pass\n print(json.dumps({\"nonce\":str(nonce)}))\nexcept Exception as error:\n msg=str(error)\n print(msg if msg.startswith(\"ASTER_NONCE_\") else \"ASTER_NONCE_STORAGE_FAILED\",file=sys.stderr)\n sys.exit(1)\nfinally:\n if lock_fd is not None: os.close(lock_fd)\n"
_LOCAL = {}

def next_signer_nonce(signer, chain_id=1666, previous=0, now_ms=None):
    if not re.fullmatch(r"0x[0-9a-fA-F]{40}", signer) or type(chain_id) is not int or chain_id <= 0:
        raise RuntimeError("ASTER_NONCE_SCOPE_INVALID")
    now = time.time_ns() // 1000000 if now_ms is None else now_ms
    if type(now) is not int or now <= 0:
        raise RuntimeError("ASTER_NONCE_CLOCK_INVALID")
    scope = hashlib.sha256((str(chain_id)+":"+signer.lower()).encode()).hexdigest()
    prior = max(previous, _LOCAL.get(scope, 0))
    directory = os.getenv("DISDEX_ASTER_NONCE_STATE_DIR", "").strip()
    shared = (os.getenv("DISDEX_ACCOUNT_LOCK_PATH") or os.getenv("DISDEX_ASTER_GLOBAL_RATE_BUDGET_PATH") or "").strip()
    if not directory and shared:
        if not os.path.isabs(shared):
            raise RuntimeError("ASTER_NONCE_SHARED_PATH_NOT_ABSOLUTE")
        directory = str(Path(shared).parent / "aster-signer-nonces")
    if not directory:
        nonce = max(now*1000, prior+1)
        if nonce > now*1000+55000000:
            raise RuntimeError("ASTER_NONCE_CLOCK_SKEW")
        _LOCAL[scope] = nonce
        return nonce
    if sys.platform != "linux" or not os.path.isabs(directory):
        raise RuntimeError("ASTER_NONCE_PERSISTENCE_LINUX_ONLY")
    try:
        os.mkdir(directory, 0o770)
        if os.geteuid() == 0:
            parent = os.lstat(Path(directory).parent)
            os.chown(directory, parent.st_uid, parent.st_gid)
    except FileExistsError:
        pass
    meta = os.lstat(directory)
    if not stat.S_ISDIR(meta.st_mode) or stat.S_ISLNK(meta.st_mode) or meta.st_mode & 2:
        raise RuntimeError("ASTER_NONCE_DIRECTORY_UNSAFE")
    result = subprocess.run([sys.executable, "-I", "-c", _NONCE_SCRIPT, directory, scope, str(now), str(prior), "5000"],
        capture_output=True, text=True, timeout=7, check=False,
        env={"PATH": "/usr/bin:/bin", "PYTHONDONTWRITEBYTECODE": "1"})
    if result.returncode:
        reason = result.stderr.strip()
        raise RuntimeError(reason if re.fullmatch(r"ASTER_NONCE_[A-Z_]+", reason) else "ASTER_NONCE_STORAGE_FAILED")
    value = json.loads(result.stdout).get("nonce")
    if not isinstance(value, str) or not re.fullmatch(r"[0-9]{1,20}", value):
        raise RuntimeError("ASTER_NONCE_RESPONSE_INVALID")
    nonce = int(value)
    _LOCAL[scope] = max(_LOCAL.get(scope, 0), nonce)
    return nonce
