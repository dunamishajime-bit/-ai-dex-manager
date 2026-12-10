#!/usr/bin/env python3
"""Protected upgrade of one already-installed, read-only ownership reader. Never starts a runner or generates an order."""
import contextlib, hashlib, json, os, re, stat, subprocess, sys, tempfile, time
from pathlib import Path
BASE='e6afd90883544bbe9d3a6bf9e13614fa9737c65a'
OLD='e59624fd412d31264d2c523e76415aa7c0976da0'
NEW='341586b0251c2b42b481269a358fe03a2fb82d19'
OLDHASH='99805c781034cfd560cc43895751700eef48e53ac91fd5fa7b67a6d40fbac371'
NEWHASH='0a773e61e4e48c056399910a744997b45a1942fa2ae465e24164ffe5d4b7d3bd'
ROOT=Path('/var/lib/disdex/unified-deploy')
REL=Path('/home/deploy/disdex-trading/releases')/BASE
UNIT='disdex-pending-exposure-reconcile.service'
MAIN=Path('/etc/systemd/system')/UNIT
DROP=Path(str(MAIN)+'.d/zzzz-pinned-v4-ownership-attestation.conf')
RETRY=DROP.parent/'zz-failure-retry.conf'
MOD=REL/'lib/disdex-pending-owner-evidence.ts'
ART=Path('/etc/disdex/pending-owner-runtime')
REG=Path('/var/lib/disdex/shared/pending-exposure.json')
STATIC={MAIN:'fb13b5ee80faa84ec36e4a658324d7046a8f9a097520a97a3849d4dba3032a26',RETRY:'04f64462241459b36ce809e28984efaa67ff0cd4d19f3124a5fa9e3c89b8d282',MOD:'3546ee6c54cfa015d775ee010188be9be09c907c7885b9f471b8c0677929a188',
 REL/'scripts/ops/deploy/disdex_pending_maintenance.py':'0c5466911b939821ac9eba858605d7ce2d8be50677508e50a6d29a2d511185c5',
 REL/'scripts/ops/deploy/disdex_pending_refresh.py':'c5a7fec23b47fa3db71f6a961320b7d5f239488121dc17a9b6d325f6b557849b',
 REL/'scripts/ops/root/disdex-pending-exposure-readonly-reconcile.ts':'61676c8bbe6680b93a1f84f5d9d20673ef99f15a4832a2b158e1280b292bf6f0',
 REL/'lib/aster-readonly-evidence-fetch.ts':'84c454ce9ecb7cd923b27abf470548f872d31eef24a7c84f44f94cc3eb2f06bd',
 REL/'lib/aster-v3-client.ts':'efbde2ac70fc6d5be8171d312a5da6b9087372d7428f5e1023f8c8977a88f577',
 REL/'lib/disdex-pending-owned-venue.ts':'a07e5e5460b39310193ec07c5dd7418003d0e8c570a2e4b5d4725092ed7d65cb',
 REL/'lib/resident-stop-observation.ts':'86ce34af8465b364b3cfe9b3a3e4d3b6e26229c318c1471c5413dc123306ba50'}
POLICY=[Path('/var/lib/disdex/shared/kill-switch.json'),Path('/etc/disdex/runner-pins.json'),ROOT/'stable4-pinned-boot-restore/plan.json',ROOT/'pending-maintenance/committed'/(BASE+'.json'),ROOT/'plans/PENDING_RECONCILE_ONLY'/(BASE+'.json'),ROOT/'current-plan.json']
def must(b,code):
 if not b:raise RuntimeError(code)
def dig(b):return hashlib.sha256(b).hexdigest()
def check(f,h,mode=None):
 s=f.lstat();must(stat.S_ISREG(s.st_mode) and s.st_uid==0 and not s.st_mode&0o022 and (mode is None or stat.S_IMODE(s.st_mode)==mode) and dig(f.read_bytes())==h,'UNEXPECTED_FILE:'+f.name)
def ctl(*args):return subprocess.check_output(['/usr/bin/systemctl',*args],text=True,timeout=15).strip()
def dirs(p):
 for f in [p,*p.parents]:
  s=f.lstat();must(stat.S_ISDIR(s.st_mode) and s.st_uid==0 and not s.st_mode&0o022,'UNTRUSTED_SYSTEM_DIRECTORY')
def profile(sha):
 base=(ART/sha).as_posix()
 return f'[Service]\nBindReadOnlyPaths={base}/owner-evidence.ts:{MOD.as_posix()}\nExecStartPre=/usr/bin/sha256sum --strict --check {base}/sha256sums\n'.encode()
def active(sha):
 must(ctl('is-active',UNIT.replace('.service','.timer'))=='active','TIMER_INACTIVE')
 must(ctl('show',UNIT,'-p','BindReadOnlyPaths','--value')==f'{ART}/{sha}/owner-evidence.ts:{MOD}:rbind','BOUND_READER_DRIFT')
 must(ctl('show',UNIT,'-p','DropInPaths','--value').split()==[str(RETRY),str(DROP)],'OTHER_DROPIN_OR_SCOPE')
 must(ctl('show',UNIT,'-p','User','--value')=='root','SERVICE_USER_DRIFT')
def immutable():return tuple(dig(f.read_bytes()) for f in POLICY)
def receipt(r,applied=False):
 expected='PENDING_READONLY_RECONCILE_'+('APPLIED' if applied else 'VERIFIED')
 must(r.get('status')==expected and all(type(r.get(k)) is int and r[k]==0 for k in ('ordersSent','cancelsSent','positionChangesSent')) and
  r.get('ownershipMode')=='PINNED_OWNER_PROOF' and r.get('positionCount')==1 and r.get('openOrderCount')==1 and
  type(r.get('registryEntries')) is int and r['registryEntries']>0 and
  all(re.fullmatch('[a-f0-9]{64}',r.get(k,'')) for k in ('beforeHash','afterHash')),'SIGNED_RESULT_REJECTED')
 must((r['beforeHash']!=r['afterHash'] and r['currentUpdatedAt']>r['priorUpdatedAt']) if applied else
      (r['beforeHash']==r['afterHash'] and r['currentUpdatedAt']==r['priorUpdatedAt']),'REGISTRY_RECEIPT_MISMATCH')
def atomic(path,raw):
 fd,tmp=tempfile.mkstemp(dir=path.parent,prefix='.pending-proof-upgrade.')
 try:
  with os.fdopen(fd,'wb') as stream:os.fchmod(stream.fileno(),0o644);stream.write(raw);stream.flush();os.fsync(stream.fileno())
  os.replace(tmp,path)
 finally:
  with contextlib.suppress(FileNotFoundError):os.unlink(tmp)
def strict_trial(pre,publish,verify,restore):
 pre()
 try:publish();verify()
 except BaseException:restore();raise
def read_locked():
 import pwd
 # Existing root authority, existing deploy account, signed GET whitelist, no grant, no new credential.
 sys.path.insert(0,str(REL/'scripts/ops/deploy'))
 import disdex_pending_maintenance as maintenance
 credentials=maintenance.load_server_credentials()
 os.environ['ASTER_USER_ADDRESS']=credentials['ASTER_USER_ADDRESS']
 maintenance.current_authority(BASE)
 return maintenance.run_signed_child(REL,pwd.getpwnam('deploy'),credentials=credentials,verify_owned=True)
def trial(payload):
 # Namespace exists only for this process tree; no global mount or installed profile is touched.
 cmd=['/usr/bin/unshare','--mount','--propagation','private','--','/bin/bash','-euc',
  'mount --bind "$1" "$2"; mount -o remount,bind,ro "$2"; exec /usr/bin/python3 -IB "$3" _signed "$2"','--',str(payload),str(MOD),str(Path(__file__).resolve())]
 p=subprocess.run(cmd,capture_output=True,text=True,timeout=65)
 if p.returncode:
  cause=next((l for l in reversed(p.stderr.splitlines()) if re.fullmatch('PENDING_MAINTENANCE_[A-Z_]+(?::[A-Z_0-9]+)?',l)),'READ_ONLY_TRIAL_REJECTED')
  raise RuntimeError(cause)
 must(p.stdout.strip()=='GET_ONLY_MATCHED_ONE_PROTECTED_POSITION','TRIAL_OUTPUT_MISMATCH')
def bind_profile(sha,digest):
 dirs(ART/sha);check(ART/sha/'owner-evidence.ts',digest,0o444)
 sums=f'{digest}  {ART}/{sha}/owner-evidence.ts\n'.encode()
 check(ART/sha/'sha256sums',dig(sums),0o444)
def publish_artifact(src):
 d=ART/NEW;dirs(ART)
 if not d.exists():
  import shutil
  with tempfile.TemporaryDirectory(dir=ART,prefix='.q102-proof.') as td:
   root=Path(td);stage=root/'candidate';stage.mkdir(mode=0o755);stage.chmod(0o755)
   (stage/'owner-evidence.ts').write_bytes(src.read_bytes());(stage/'owner-evidence.ts').chmod(0o444)
   (stage/'sha256sums').write_text(f'{NEWHASH}  {d}/owner-evidence.ts\n');(stage/'sha256sums').chmod(0o444)
   os.rename(stage,d)
 bind_profile(NEW,NEWHASH)
def deploy(mode,stage):
 import fcntl
 must(mode in ['preflight','apply'] and re.fullmatch(r'/run/disdex-q102-pending-proof/[0-9]+',str(stage)),'WRONG_SCOPE')
 dirs(stage);dirs(DROP.parent);dirs(ART);rst=ROOT.lstat();must(stat.S_ISDIR(rst.st_mode) and rst.st_uid==0 and stat.S_IMODE(rst.st_mode)==0o700,'DEPLOYMENT_ROOT_UNTRUSTED');must(os.geteuid()==0 and not (ROOT/'pending-maintenance/revoked').exists(),'REVOKED_OR_NOT_ROOT')
 fd=os.open(ROOT/'deployment-execution.lock',os.O_RDONLY|os.O_NOFOLLOW);locked=False
 def lock():
  nonlocal locked
  deadline=time.monotonic()+20
  while True:
   try:fcntl.flock(fd,fcntl.LOCK_EX|fcntl.LOCK_NB);locked=True;return
   except BlockingIOError:
    if time.monotonic()>deadline:raise RuntimeError('DEPLOYMENT_LOCK_BUSY')
    time.sleep(.25)
 def unlock():
  nonlocal locked
  fcntl.flock(fd,fcntl.LOCK_UN);locked=False
 def prev():
  for k,v in STATIC.items():check(k,v)
  check(DROP,'7957289bb162f5e3e81e81bbab6255666434b87922a16cbba7a8e9d5eb10adcf',0o644)
  must(DROP.read_bytes()==profile(OLD),'OLD_PROFILE_TEXT_CHANGED');bind_profile(OLD,OLDHASH);active(OLD)
 lock()
 try:
  prev();before=immutable();raw=(stage/'owner-evidence.ts');check(raw,NEWHASH,0o400)
  # Stage is root-only. Bind 0444 trial payload read-only inside a private mount namespace.
  probe=stage/'proof-readonly.ts'
  with probe.open('xb') as f:f.write(raw.read_bytes())
  probe.chmod(0o444);check(probe,NEWHASH,0o444)
  def pre():prev();trial(probe);must(immutable()==before,'PROTECTION_CHANGED_PREFLIGHT')
  if mode=='preflight':pre();print('PREFLIGHT_VERIFIED_NO_ORDER_NO_REGISTRY_WRITE');return
  results=ROOT/'pending-maintenance/results'
  baseline_files=set(results.glob('*.json'))
  def put():
   publish_artifact(raw);atomic(DROP,profile(NEW));ctl('daemon-reload');active(NEW);must(immutable()==before,'PROTECTION_CHANGED_ON_PUBLISH')
  def post():
   # Let the existing timer acquire its shared deployment lock; never trigger or restart it.
   unlock();deadline=time.monotonic()+240;seen=set()
   while time.monotonic()<deadline:
    time.sleep(5)
    for f in sorted(set(results.glob('*.json'))-baseline_files-seen):
     seen.add(f);s=f.lstat();must(stat.S_ISREG(s.st_mode) and s.st_uid==0 and not s.st_mode&0o022,'UNTRUSTED_RESULT')
     row=json.loads(f.read_bytes());must(row.get('sourceSha')==BASE and row.get('ordersEnabled') is False and row.get('scope')=='PENDING_RECONCILE_ONLY' and row.get('authorizationMethod')=='ROOT_COMMITTED_NO_ORDER_MAINTENANCE' and row.get('status')=='PENDING_MAINTENANCE_RECONCILED','NATIVE_RECEIPT_INVALID')
     receipt(row['result'],True);lock();active(NEW);must(immutable()==before,'POLICY_CHANGED_SINCE_PREFLIGHT')
     reg=json.loads(REG.read_bytes());must(reg.get('updatedAt')==row['result']['currentUpdatedAt'] and dig(REG.read_bytes())==row['result']['afterHash'],'POSTWRITE_HASH_MISMATCH')
     print('NATIVE_TIMER_RECEIPT_OK orders=0 cancels=0 positionChanges=0');return
   raise RuntimeError('NO_VERIFIED_NATIVE_TIMER_RECEIPT')
  def restore():
   if not locked:lock()
   current=DROP.read_bytes()
   if current==profile(NEW):atomic(DROP,profile(OLD));ctl('daemon-reload');active(OLD)
   else:must(current==profile(OLD),'UNEXPECTED_THIRD_PARTY_CHANGE')
  strict_trial(pre,put,post,restore)
 finally:
  if locked:unlock()
  os.close(fd)
if __name__=='__main__':
 try:
  if sys.argv[1]=='_signed':
   must(len(sys.argv)==3 and Path(sys.argv[2])==MOD and dig(MOD.read_bytes())==NEWHASH,'ISOLATED_READER_MISMATCH')
   receipt(read_locked());print('GET_ONLY_MATCHED_ONE_PROTECTED_POSITION')
  else:
   must(len(sys.argv)==3,'ARGUMENT_SCOPE');deploy(sys.argv[1],Path(sys.argv[2]))
 except Exception as err:
  message=str(err).splitlines()[0]
  print(message if re.fullmatch(r'[A-Z0-9_:.-]{1,150}',message) else type(err).__name__,file=sys.stderr);sys.exit(2)
