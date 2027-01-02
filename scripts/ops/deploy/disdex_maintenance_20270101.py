"""Pinned, no-order maintenance. No Runner, strategy, order or risk-state writes."""
import datetime
import hashlib
import json
import os
from pathlib import Path
import re
import stat
import subprocess
import sys
import time

ROOT = Path('/var/lib/disdex')
SHARED = ROOT / 'shared'
OPS = ROOT / 'unified-deploy'
BOOT = OPS / 'stable4-pinned-boot-restore'
RELEASES = Path('/home/deploy/disdex-trading/releases')
SYSTEM = Path('/etc/systemd/system')
REPO = 'dunamishajime-bit/-ai-dex-manager'
JOB = 'disdex-pending-exposure-reconcile'
TIMER = JOB + '.timer'
RETRY = JOB + '-retry.timer'
SERVICE = JOB + '.service'
COLD = 'disdex-stable4-pinned-boot-restore.service'
FILE = 'disdex-maintenance-20270101.json'
CHECKS = ('disdex-runner-watchdog.timer', 'disdex-v4-resident-stop-crosscheck.timer',
          'disdex-runner-health-snapshot.timer')
HEX = re.compile('[0-9a-f]{40}')
MAX_AGE = {'V12_V4':180, 'PENGU_V8':3900, 'QUALITY102_CAUSAL_V1':3900,
           'FET_BRK48_RESIDUAL':300, 'HYPE_TREND_LONG':300, 'V52':300, 'IDLE_PRIORITY_SHORT':600}


def require(ok, code):
    if not ok:
        raise ValueError(code)


def digest(data):
    return hashlib.sha256(data).hexdigest()


def read(p, limit=8000000):
    meta = p.lstat()
    require(stat.S_ISREG(meta.st_mode) and meta.st_size <= limit, 'UNSAFE_EVIDENCE')
    return json.loads(p.read_bytes())


def trusted(p):
    m = p.lstat()
    require(m.st_uid == 0 and not m.st_mode & 0o022 and stat.S_ISREG(m.st_mode), 'UNTRUSTED_FILE')
    return p.read_bytes()


def system(*args):
    r = subprocess.run(['/usr/bin/systemctl', *args], capture_output=True, timeout=45, text=True)
    require(r.returncode == 0, 'UNIT_QUERY_OR_TRANSITION_FAILED')
    return r.stdout.strip()


def props(unit, keys):
    rows = {}
    for line in system('show', unit, '-p', keys).splitlines():
        key, value = line.split('=', 1)
        rows[key] = (rows.get(key, '') + ' ' + value).strip()
    return rows


def ms():
    return time.time_ns() // 1000000


def fresh(value, seconds):
    return type(value) is int and 0 <= ms() - value <= seconds * 1000


def boot_plan(cfg):
    raw = trusted(BOOT / 'plan.json')
    require(digest(raw) == cfg['boot'], 'BOOT_DRIFT')
    plan = json.loads(raw)
    require(len(plan['runners']) == 7 and {r['scope'] for r in plan['runners']} == set(MAX_AGE), 'SCOPE')
    require(digest(trusted(BOOT / 'restore.py')) == cfg['controller'], 'BOOT_CONTROLLER')
    require(digest(trusted(BOOT / 'disdex_runner_scoped_order_enable.py')) == cfg['helper'], 'BOOT_HELPER')
    require(system('is-enabled', COLD) == 'enabled', 'BOOT_DISABLED')
    for k in ('current', 'previous'):
        require((RELEASES.parent / k).resolve(strict=True) == RELEASES / plan['trading' + k.title()], 'SELECTOR')
    hold = SHARED / 'kill-switch.json'
    data = hold.read_bytes()
    require(digest(data) == plan['holdSha256'] and json.loads(data)['active'] is True, 'HOLD_DRIFT')
    for peer in plan['safety']:
        st = props(peer['unit'], 'ActiveState,SubState,MainPID,WorkingDirectory')
        require(st['ActiveState'] == 'active' and st['SubState'] == 'running' and int(st['MainPID']) > 0
                and st['WorkingDirectory'] == str(RELEASES / peer['sha']), 'PEER_SERVICE')
    return plan


def check_runners(cfg):
    plan = boot_plan(cfg)
    pins = read(Path('/etc/disdex/runner-pins.json'))['runners']
    result = {}
    for row in plan['runners']:
        name, unit, sha = row['scope'], row['unit'], row['sha']
        pin = pins[name]
        require([pin['sha'], pin['serviceUnit']] == row['pin'] == [sha, unit], 'PIN_DRIFT')
        st = props(unit, 'ActiveState,SubState,MainPID,NRestarts,NeedDaemonReload,WorkingDirectory,FragmentPath,DropInPaths')
        require(st['ActiveState']=='active' and st['SubState']=='running' and st['NeedDaemonReload']=='no'
                and int(st['MainPID']) > 0 and st['WorkingDirectory']==str(RELEASES/sha), 'UNIT_STATE')
        require(trusted(RELEASES / sha / '.disdex-release-sha').decode().strip() == sha, 'MARKER')
        files = dict(row['artifacts'])
        require(set(st['DropInPaths'].split()+[st['FragmentPath']]) ==
                {p for p in files if p.endswith(('.conf','.service'))}, 'UNIT_FILES')
        for f, h in files.items():
            require(digest(trusted(Path(f))) == h, 'ARTIFACT')
        permit, = [read(Path(p)) for p in files if p.endswith('.order-enable.json')]
        require(permit['approvedSha'] == sha and permit['scope'] == name and permit['ordersEnabled'] is True
                and permit['expiresAt'] > ms()+120000 and permit['killSwitchSha256']==plan['holdSha256'], 'PERMIT')
        tick = read(ROOT / 'runner-health/ticks' / (name.lower().replace('_','-')+'.json'))
        pid = int(tick['mainPid'])
        group = (Path('/proc')/str(pid)/'cgroup').read_bytes()
        require(pid > 0 and tick['runtimeSha']==tick['expectedSha']==sha and tick['serviceUnit']==unit
                and tick['runnerId']==name and tick.get('mode')!='MONITOR_ONLY' and ('/'+unit).encode() in group
                and group==(Path('/proc')/st['MainPID']/'cgroup').read_bytes()
                and (Path('/proc')/str(pid)/'cwd').resolve()==RELEASES/sha
                and fresh(tick['tickCompletedAt'],MAX_AGE[name])
                and tick['status'] not in ('error','failed','locked','manual-review'), 'TICK')
        result[name] = (pid, st['MainPID'], st['NRestarts'])
    for u in CHECKS:
        require(system('is-active', u) == 'active', 'WATCHDOG')
    return result

def guards():
    pending = read(SHARED/'pending-exposure.json')
    require(pending['accountScope']=='ASTER_FUTURES' and all(r['status']=='RELEASED' for r in pending['entries']), 'PENDING')
    dd = read(SHARED/'stable4-live/dd-ledger.json')
    require(dd['liveEvidence']['status']=='RECONCILED' and dd['liveEvidence']['openPositions']==0
            and dd['state']['proofId']==dd['signedBasis']['proofId']==dd['fkpHistory']['proofId']
            and not dd['fkpHistory']['active'] and fresh(dd['state']['updatedAt'],120), 'DD')
    risk = read(SHARED/'crypto-daily-risk.json')
    require(risk['tripped'] is False and risk['maximumLossPct']==7.5 and risk['lossPct']<7.5
            and fresh(risk['updatedAt'],90), 'RISK')
    margin = read(SHARED/'margin-risk/guard-live.json')
    require(margin['stage']=='HEALTHY' and margin['ordersAllowed'] is True
            and fresh(margin['checkedAt'],330), 'MARGIN')
    stop = read(SHARED/'resident-stop-v4-verification.json')
    seen = read(SHARED/'resident-stop-observation.json')
    require(stop['status']=='HEALTHY' and stop['effectiveUnprotectedCount']==0 and fresh(stop['checkedAt'],180)
            and seen['ok'] is True and seen['readOnly'] is True and not seen['positions']
            and not seen.get('orphanStops') and fresh(seen['checkedAt'],180), 'STOP')
    snap = read(Path('/etc/disdex/v12-v4-evidence/refresh-commit.json'))['evidencePayloads']['establishedAsterOrders']
    captured = int(datetime.datetime.fromisoformat(snap['capturedAt'].replace('Z','+00:00')).timestamp()*1000)
    require(snap['signedGet'] is True and snap['mutationCalls']==0 and fresh(captured,180)
            and not snap['openOrders'] and all(float(r['positionAmt'])==0 for r in snap['positions']), 'VENUE')
    require(all(not os.path.lexists(SHARED / p) for p in ['account-order.lock','aster-rate-budget.json.lock']), 'OCCUPIED')
    budget = read(SHARED/'aster-rate-budget.json')
    require(budget['schema']=='disdex-aster-rate-budget/v1' and budget.get('cooldownUntil',0)<=ms(), 'COOLDOWN')
    return dd['liveEvidence']['baselineAt'], pending['updatedAt']


def stable(cfg, timeout=230):
    end = time.monotonic()+timeout
    while True:
        try:
            pids = check_runners(cfg)
            baseline, last = guards()
            return pids, baseline, last
        except ValueError as e:
            if str(e) not in ('OCCUPIED','VENUE','DD','STOP','RISK','MARGIN','TICK') or time.monotonic() >= end:
                raise
            time.sleep(3)


# Read only. Never take a trading lock or write to the shared API ledger.
PREVIOUS_PACER = r"""import os, json, time, stat
from pathlib import Path

def available(folder, now):
    for name in ('account-order.lock','aster-rate-budget.json.lock'):
        if os.path.lexists(folder / name):
            return False
    fd = os.open(folder / 'aster-rate-budget.json', os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)
    with os.fdopen(fd, 'rb') as f:
        s = os.fstat(f.fileno())
        if not stat.S_ISREG(s.st_mode) or s.st_size > 4096:
            return False
        d = json.loads(f.read(4097))
    return (d.get('schema') == 'disdex-aster-rate-budget/v1'
            and type(d.get('nextAllowedAt')) is int and d['nextAllowedAt'] <= now
            and type(d.get('cooldownUntil',0)) is int and d.get('cooldownUntil',0) <= now)

def wait_quiet(probe, sleep):
    consecutive = 0
    for i in range(33):
        consecutive = consecutive + 1 if probe() else 0
        if consecutive >= 3:
            return True
        if i < 32:
            sleep(0.125)
    return False

if __name__=='__main__':
    def probe():
        try:
            return available(Path('/var/lib/disdex/shared'),time.time_ns()//1000000)
        except (ValueError,TypeError,AttributeError,OSError):
            return False
    # A nonzero condition other than 255 would silently skip the retry timer.
    raise SystemExit(0 if wait_quiet(probe,time.sleep) else 255)
"""

# Same read-only checks and return codes. The additional samples happen
# before acquiring any lock or invoking the signed reconciliation worker.
PACER = PREVIOUS_PACER.replace('range(33)', 'range(65)').replace('i < 32:', 'i < 64:')
ROLLBACK = 'Restore only the verified previous quiet probe. Keep the service, timers, retry and Runners unchanged.'


def quiet_path():
    return SYSTEM/(SERVICE+'.d')/'monitor-quiet.py'


def quiet_version():
    data = trusted(quiet_path())
    require(data in (PREVIOUS_PACER.encode(), PACER.encode()), 'QUIET_DRIFT')
    return data == PACER.encode()


def replace_quiet(previous, desired):
    import tempfile
    path = quiet_path()
    require(previous != desired and quiet_version() == previous, 'QUIET_DRIFT')
    tmp = tempfile.NamedTemporaryFile(dir=path.parent, delete=False)
    staged = Path(tmp.name)
    try:
        with tmp as out:
            out.write((PACER if desired else PREVIOUS_PACER).encode())
            out.flush()
            os.fchmod(out.fileno(), 0o644)
            os.fsync(out.fileno())
        require(quiet_version() == previous, 'QUIET_DRIFT')
        os.replace(staged, path)
    finally:
        staged.unlink(missing_ok=True)


def configs():
    d = SYSTEM / (SERVICE+'.d')
    return {
        d/'monitor-quiet.py': PACER.encode(),
        d/'70-monitor-quiet.conf': ('[Service]\nExecCondition=/usr/bin/python3 -IB '+str(d/'monitor-quiet.py')+'\n').encode(),
        SYSTEM/(TIMER+'.d')/'70-refresh.conf': b'[Timer]\nOnUnitActiveSec=\nOnBootSec=30s\nOnUnitActiveSec=60s\nRandomizedDelaySec=5s\nAccuracySec=1s\n',
        SYSTEM/(RETRY+'.d')/'70-refresh.conf': b'[Timer]\nOnActiveSec=\nOnActiveSec=6s\nRandomizedDelaySec=2s\nAccuracySec=1s\n',
    }


def layout(cfg):
    wanted = configs()
    present = 0
    for path, content in wanted.items():
        if path.parent.exists():
            m = path.parent.lstat()
            require(stat.S_ISDIR(m.st_mode) and m.st_uid==0 and not m.st_mode & 0o022, 'DROPIN_DIR')
        if os.path.lexists(path):
            if path == quiet_path():
                quiet_version()
            else:
                require(trusted(path)==content, 'UNEXPECTED_DROPIN')
            present += 1
    require(present in (0,len(wanted)), 'PARTIAL_CONFIG')
    for unit in (TIMER, RETRY, SERVICE, COLD):
        meta = props(unit, 'FragmentPath,DropInPaths,NeedDaemonReload')
        require(meta['NeedDaemonReload']=='no', 'RELOAD_PENDING')
        paths = set(meta['DropInPaths'].split()+[meta['FragmentPath']])
        base = {SYSTEM/k for k in cfg['units'] if k==unit or k.startswith(unit+'.d/')}
        for p in base:
            require(digest(trusted(p))==cfg['units'][str(p.relative_to(SYSTEM))], 'UNIT_HASH')
        extra = {p for p in wanted if p.parent.name == unit+'.d' and p.suffix=='.conf'} if present else set()
        require(paths == {str(p) for p in base|extra}, 'DROPIN_DRIFT')
    return bool(present)


def verify_effective():
    regular = props(TIMER, 'ActiveState,TimersMonotonic,RandomizedDelayUSec,AccuracyUSec')
    retry = props(RETRY, 'TimersMonotonic,RandomizedDelayUSec')
    require(regular['ActiveState']=='active' and 'OnUnitActiveUSec=1min ' in regular['TimersMonotonic']
            and regular['TimersMonotonic'].count('OnUnitActiveUSec=')==1
            and regular['RandomizedDelayUSec']=='5s' and regular['AccuracyUSec']=='1s', 'TIMER_EFFECTIVE')
    require('OnActiveUSec=6s ' in retry['TimersMonotonic'] and retry['RandomizedDelayUSec']=='2s', 'RETRY_EFFECTIVE')
    require('monitor-quiet.py' in props(SERVICE,'ExecCondition')['ExecCondition'], 'QUIET_CONDITION')


def switch(cfg, enable):
    import tempfile
    state = layout(cfg)
    if state == enable:
        if enable:
            verify_effective()
        return
    def reload_units():
        system('daemon-reload')
        system('restart', TIMER)
    touched = []
    def add(p, b):
        p.parent.mkdir(mode=0o755,exist_ok=True)
        with tempfile.NamedTemporaryFile(dir=p.parent, delete=False) as f:
            f.write(b)
            f.flush()
            os.fchmod(f.fileno(), 0o644)
            os.fsync(f.fileno())
        try:
            os.link(f.name,p)
        finally:
            os.unlink(f.name)
    def remove(p, b):
        require(trusted(p)==b,'REMOVE_MISMATCH')
        p.unlink()
    try:
        for path, content in configs().items():
            (add if enable else remove)(path,content)
            touched.append((path,content))
        reload_units()
        require(layout(cfg)==enable,'READBACK')
        if enable:
            verify_effective()
    except BaseException:
        for p,b in reversed(touched):
            (remove if enable else add)(p,b)
        reload_units()
        require(layout(cfg)==state,'ROLLBACK_FAILED')
        raise

def config(raw):
    cfg = json.loads(raw)
    require(cfg['schema']=='disdex-monitor-maintenance/20270101' and cfg['ordersEnabled'] is False
            and cfg['restartRunners'] is False and cfg['operation']=='ALL_RUNNERS_MONITOR_REFRESH'
            and cfg['scope']=='FULL_PROJECT' and cfg['changes']==dict(intervalSeconds=60,jitterSeconds=5,
            retrySeconds=6,retryJitterSeconds=2,quietWindowMs=250,quietWaitLimitMs=8000,
            keepExistingPacing=True,keepFreshnessLimitSeconds=90), 'PLAN')
    require(cfg['priorQuietSha256'] == digest(PREVIOUS_PACER.encode()) == '2c3bcf67aa57026ce5d5b3be5ea27978b456ee48d6c785e7a783fdd9c03c2300'
            and cfg['quietSha256'] == digest(PACER.encode()) == 'cef22bdacc05d5a12e0e05ff202e96baf90f58f006973ba66a2b123e6d96653b'
            and cfg['rollback'] == ROLLBACK, 'QUIET_PLAN')
    require(len(cfg['units'])==7 and all(re.fullmatch('[0-9a-f]{64}',h) for h in cfg['units'].values()), 'HASHES')
    return cfg


def after_refresh(cfg, before, expect_change, start):
    end = time.monotonic()+220
    while time.monotonic()<end:
        data = read(SHARED/'pending-exposure.json')
        if not expect_change or (data['updatedAt']>max(start,before[2]) and fresh(data['updatedAt'],90)):
            snapshot = stable(cfg)
            require(before[:2]==snapshot[:2], 'IDENTITY_CHANGED')
            if not expect_change or fresh(snapshot[2],90):
                return
        time.sleep(3)
    raise ValueError('REFRESH_TIMEOUT')


def root(mode, raw, head, grant):
    import fcntl
    cfg = config(raw)
    require(os.geteuid()==0 and HEX.fullmatch(head) and mode in ('check','apply','rollback'), 'CONTEXT')
    lock = OPS/'deployment-execution.lock'
    trusted(lock)
    with lock.open('rb') as fp:
        # Readers and signed reconciliation must remain live during observation.
        fcntl.flock(fp, fcntl.LOCK_SH|fcntl.LOCK_NB)
        require(layout(cfg), 'MAINTENANCE_INCOMPLETE')
        verify_effective()
        old = quiet_version()
        before = stable(cfg,185)
        if mode=='check':
            return 'CONFIG_CURRENT' if old else 'CHECK_READY'
        def exclusive():
            for _ in range(80):
                try:
                    fcntl.flock(fp, fcntl.LOCK_EX|fcntl.LOCK_NB)
                    return
                except BlockingIOError:
                    time.sleep(0.25)
            raise ValueError('BUSY')
        exclusive()
        enable = mode=='apply'
        require(old != enable, 'NO_CHANGE')
        require(layout(cfg) and quiet_version()==old and check_runners(cfg)==before[0] and guards()[0]==before[1], 'PREFLIGHT_DRIFT')
        verify_effective()
        from disdex_owner_approval import verify
        verify(grant, OPS/'owner-approval-public.pem', REPO, head, 'FULL_PROJECT',
               'dunamishajime-bit', digest(raw), nonce_dir=OPS/'nonces',
               route='GITHUB_ACTIONS', orders_enabled=False)
        start = ms()
        replace_quiet(old, enable)
        try:
            require(quiet_version()==enable, 'QUIET_READBACK')
            fcntl.flock(fp, fcntl.LOCK_SH)
            after_refresh(cfg, before, True, start)
            require(layout(cfg) and quiet_version()==enable, 'POST_LAYOUT')
            verify_effective()
        except BaseException:
            exclusive()
            require(layout(cfg), 'ROLLBACK_LAYOUT')
            replace_quiet(enable, old)
            require(quiet_version()==old, 'ROLLBACK_FAILED')
            raise
        return 'APPLIED_VERIFIED' if enable else 'ROLLED_BACK'


def redeem(raw, head):
    import urllib.request
    env = os.environ
    class NoRedirect(urllib.request.HTTPRedirectHandler):
        def redirect_request(self, *a, **kw):
            raise ValueError('REDIRECT')
    request_id = env['APPROVAL_ID']
    require(re.fullmatch('[a-f0-9]{8}(?:-[a-f0-9]{4}){3}-[a-f0-9]{12}',request_id), 'ID')
    fields = dict(action='redeem',approval_id=request_id,target_sha=head,plan_sha256=digest(raw),
                  run_id=env['GITHUB_RUN_ID'], operation='ALL_RUNNERS_MONITOR_REFRESH',scope='FULL_PROJECT')
    req = urllib.request.Request('https://professional-dismanager.net/api/system/deploy-approval',
        data=json.dumps(fields).encode(),method='POST',
        headers={'Authorization':'Bearer '+env['BRIDGE'],'Content-Type':'application/json'})
    with urllib.request.build_opener(NoRedirect).open(req,timeout=15) as f:
        doc = json.load(f)
    item = doc['approval']
    require(doc['ok'] is True and item['id']==request_id and item['operation']==fields['operation']
            and item['scope']==fields['scope'] and item['ordersEnabled'] is False
            and item['targetSha']==head and item['planSha256']==digest(raw), 'IDENTITY')
    token = doc['token']
    require(isinstance(token,str) and 0<len(token)<=16384 and re.fullmatch('[A-Za-z0-9+/=]+',token), 'TOKEN')
    return token


def dispatch():
    import tempfile
    env = os.environ
    head, mode = env['GITHUB_SHA'], env['MODE']
    require(env['GITHUB_REF']=='refs/heads/master' and env['GITHUB_REPOSITORY']==REPO
            and env['GITHUB_ACTOR']=='dunamishajime-bit' and env['GITHUB_RUN_ATTEMPT']=='1'
            and HEX.fullmatch(head) and mode in ('check','apply','rollback'), 'DISPATCH')
    raw = (Path('docs/implementation')/FILE).read_bytes()
    config(raw)
    require(digest(raw)==env['PLAN_SHA256'],'PLAN_HASH')
    port = env.get('SSH_PORT') or '22'
    require(port.isdigit() and 1<=int(port)<=65535 and re.fullmatch('[a-zA-Z0-9.-]+',env['HOST']), 'SSH')
    with tempfile.TemporaryDirectory() as tmp:
        key,known = Path(tmp)/'key', Path(tmp)/'known_hosts'
        for p,k in [(key,'ROOT_KEY'),(known,'KNOWN_HOSTS')]:
            v=env[k].lstrip('\ufeff').replace('\r','').strip()
            require(v,'SSH_INPUT')
            p.write_text(v+'\n')
            p.chmod(0o600)
        args=['ssh','-F','/dev/null','-T','-i',str(key),'-p',port,'-o','IdentitiesOnly=yes',
              '-o','BatchMode=yes','-o','StrictHostKeyChecking=yes','-o','UserKnownHostsFile='+str(known),
              '-o','ConnectTimeout=12','-o','ServerAliveInterval=15','-o','ServerAliveCountMax=5',
              'root@'+env['HOST'],'/usr/bin/python3 -I -B -']
        path=Path(__file__)
        host_code = path.read_text().split('\ndef redeem(')[0]
        verifier = ''
        for name in ['disdex_deployment_contract','disdex_owner_approval']:
            src=path.with_name(name+'.py').read_text()
            verifier += ('import types\nm=types.ModuleType('+repr(name)+')\nsys.modules[m.__name__]=m\n'
                         'exec(compile('+repr(src)+',m.__name__,"exec"),m.__dict__)\n')
        def remote(action,token):
            script=host_code+'\n'+(verifier if token else '')+(
                '\ntry:\n print(root(MODE,RAW,HEAD,GRANT))\n'
                'except Exception as e:\n'
                ' print("HELD",str(e) if re.fullmatch("[A-Z_]{2,42}",str(e)) else type(e).__name__)\n'
                ' sys.exit(1)\n')
            args_line = 'MODE,RAW,HEAD,GRANT='+repr((action,raw,head,token))+'\n'
            p=subprocess.run(args,input=(args_line+script).encode(),capture_output=True,
                             timeout=760,env={'PATH':'/usr/bin:/bin'})
            status=p.stdout.decode(errors='replace').strip()
            if re.fullmatch('HELD [A-Za-z_]{2,42}',status):
                print(status,flush=True)
            require(p.returncode==0 and status in {'check':('CHECK_READY','CONFIG_CURRENT'),
                 'apply':('APPLIED_VERIFIED',),'rollback':('ROLLED_BACK',)}[action], 'ROOT_CHECK')
            print(status,flush=True)
        remote('check','')
        if mode!='check':
            remote(mode,redeem(raw,head))


if __name__=='__main__':
    try:
        dispatch()
    except Exception as exc:
        print('MAINTENANCE_HELD', str(exc) if re.fullmatch('[A-Z_]{2,42}',str(exc)) else type(exc).__name__)
        sys.exit(1)
