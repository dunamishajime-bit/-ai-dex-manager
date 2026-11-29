"""GPT03 immutable baseline, offline only. Never grants release authority."""
import argparse, hashlib, json, os, subprocess
from pathlib import Path
ROOT=Path(__file__).resolve().parents[2]
BASE="41a7674285f6db85714d7030beac9c7c458655ff"
MANIFEST=ROOT/"docs/research/gpt03-data-infrastructure/source-manifest.json"
GROUPS={
"V4":["lib/v12-v4-adopted-r21.ts","lib/v12-v4-runner-engine.ts","lib/v12-v4-production-lifecycle.ts","config/v12V4AdoptionRiskPolicy.ts"],
"PENGU":["lib/pengu-adopted-p91.ts","lib/pengu-dual-ls-v2-portfolio-runner.ts","lib/pengu-short-v20.ts","config/penguDualLsV2Runtime.ts"],
"Q102":["lib/disdex-quality102-causal-v1-runner.ts","lib/disdex-quality102-causal-v4-signal.ts","lib/disdex-quality102-highvol-d126.ts","config/q102FamilySideGross.json"],
"IDLE":["lib/idle-priority-short-runner.ts","lib/idle-priority-short-signal.ts","config/idlePriorityShortPolicy.ts","config/idlePriorityShortRuntime.ts"],
"FET":["lib/fet-brk48-live-runner.ts","lib/fet-brk48-signal.ts","config/fetBrk48Runtime.ts","lib/stable4-fet-offline-m5-exit.ts"],
"HYPE":["lib/hype-trend-long-runner.ts","lib/hype-trend-long-signal.ts","lib/hype-h48-native-stop8-coordinator.ts","config/hypeTrendLongPolicy.ts","lib/stable4-hype-offline-m5-exit.ts"],
"V52":["scripts/disdex_v52_aster_only_legacy_engine.py","scripts/disdex_v52_aster_only_live_engine.py","config/v52V50Runtime.json","scripts/disdex_v52_daily_loss.py"]}
def sha(b): return hashlib.sha256(b).hexdigest()
def git(*args): return subprocess.check_output(["git",*args],cwd=ROOT)
def tree():
    entries=[]
    for item in git("ls-tree","-r","-z",BASE).split(b"\0"):
        if not item: continue
        meta,path=item.split(b"\t",1); mode,kind,oid=meta.decode().split()
        if kind!="blob" or mode not in ("100644","100755"): raise ValueError("unsupported tree entry")
        entries.append((path.decode(),mode,oid))
    return entries
def read_blobs(entries):
    with subprocess.Popen(["git","cat-file","--batch"],cwd=ROOT,stdin=subprocess.PIPE,stdout=subprocess.PIPE) as p:
        for path,mode,oid in entries:
            p.stdin.write((oid+"\n").encode());p.stdin.flush()
            header=p.stdout.readline().split()
            if len(header)!=3 or header[0].decode()!=oid or header[1]!=b"blob": raise ValueError("blob missing")
            b=p.stdout.read(int(header[2]))
            if p.stdout.read(1)!=b"\n": raise ValueError("invalid blob framing")
            yield path,mode,oid,b
        p.stdin.close()
def record():
    files={path:{"gitBlob":oid,"mode":mode,"sha256":sha(b),"bytes":len(b)} for path,mode,oid,b in read_blobs(tree())}
    for paths in GROUPS.values():
        if not set(paths)<=files.keys(): raise ValueError("runner source missing")
    return {"schema":"stable4-gpt03-offline-base/v1","baseCommit":BASE,"orderAuthority":False,"productionEligible":False,"runners":{k:{"baseCommit":BASE,"representativePaths":v} for k,v in GROUPS.items()},"files":files}
def exact_or_crlf(raw,base):
    return raw==base or (b"\r" not in base and b"\0" not in base and raw==base.replace(b"\n",b"\r\n"))
def verify(restore=False):
    m=json.loads(MANIFEST.read_bytes())
    if m!=record(): raise ValueError("manifest differs from immutable Git baseline")
    changed=[]; converted=[]; restored=0
    for path,mode,oid,b in read_blobs(tree()):
        p=ROOT/path
        if not p.is_file() or p.is_symlink() or not p.resolve().is_relative_to(ROOT): changed.append(path);continue
        raw=p.read_bytes()
        if raw==b: continue
        if exact_or_crlf(raw,b):
            converted.append(path)
            if restore: p.write_bytes(b);restored+=1
        else: changed.append(path)
    result={"baseCommit":BASE,"files":len(m["files"]),"runners":len(GROUPS),"changed":changed,"crlfOnly":len(converted),"restored":restored,"orderAuthority":False}
    print(json.dumps(result))
    if changed or (converted and not restore): raise SystemExit(1)
    return result
if __name__=="__main__":
    a=argparse.ArgumentParser();a.add_argument("--initialize",action="store_true");a.add_argument("--restore-crlf",action="store_true");args=a.parse_args()
    if args.initialize:
        if MANIFEST.exists(): raise SystemExit("manifest already exists")
        MANIFEST.parent.mkdir(parents=True,exist_ok=True)
        MANIFEST.write_bytes((json.dumps(record(),sort_keys=True,separators=(",",":"))+"\n").encode())
    verify(args.restore_crlf)
