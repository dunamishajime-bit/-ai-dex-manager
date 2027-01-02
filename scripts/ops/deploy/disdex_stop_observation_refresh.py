"""Signed phased read and STOP observation upgrade for the existing risk writer."""
import hashlib
import json
import os
from pathlib import Path
import re
import stat
import subprocess
import sys
import tempfile
import time
import types

REPO = 'dunamishajime-bit/-ai-dex-manager'
HEX = re.compile('[0-9a-f]{40}')
FILE = 'disdex-stop-observation-refresh.json'
SCOPE = 'SHARED_CRYPTO_RISK_ONLY'
OP = 'SHARED_CRYPTO_RISK_WRITER'
SHA = '2737c30e1f6d014d24a2c6d025e7f91332bf7962'
WRITER = 'disdex-shared-crypto-risk@'+SHA+'.service'
SYSTEM = Path('/etc/systemd/system')
BASE = SYSTEM/'disdex-shared-crypto-risk@.service'
CERT = SYSTEM/(WRITER+'.d')/'60-certified-no-order-scope.conf'
BIND = CERT.parent/'61-q102-stop-observation.conf'
MOUNT = Path('/home/deploy/disdex-trading/releases')/SHA/'lib/resident-stop-observation.ts'
STORE = Path('/etc/disdex/q102-shared-stop-observation')
PRIOR = STORE/'refresh-e96c94e9436e877411cc5860b882ffbc47107e3e'
AGGREGATE = MOUNT.with_name('disdex-shared-crypto-risk-writer.ts')
INPUT_HASH = '1bc370b7601a1258c72e0117644985dd21052ed02db928f3749bcb20d30bb5bf'
OUTPUT_HASH = 'bf1e2f4865f0f6159532e26478af265ad1f5106ffd594209c2db8d113bc1474b'
OLD_HASH = '8511c844857d1ceb4c24bdb42f99671b2bc5b6652258018636b98eb4981a7f51'
OLD_BIND = '10536ea256308257a9f0dc0f515e25a642e9c98716741475fa0d3c438c989280'
NEW_HASH = '8511c844857d1ceb4c24bdb42f99671b2bc5b6652258018636b98eb4981a7f51'
POLICY_HASH = 'e1dd6b6787dd52e99be3aed2822fdd7f03e3b63457253cf860a81686506a6e00'
PLAN_HASH = '90b33235896833291f8ebf9e0dd79b24041fdcd00056ddd9952804f8d16a85a3'


def require(value, code):
    if not value:
        raise ValueError(code)


def digest(data):
    return hashlib.sha256(data).hexdigest()


def config(raw, payload):
    expected = dict(schema='disdex-stop-observation-refresh/v1', operation=OP, scope=SCOPE,
                    target='professional-dismanager.net', writerSha=SHA, ordersEnabled=False,
                    restartRunners=False, preserveHold=True, preserveStops=True,
                    preserveDailyLossLatch=True, priorModule=OLD_HASH, priorBinding=OLD_BIND,
                    module=NEW_HASH, maxLocalDeferralRetries=1, maxQueueYieldMs=3000, maxLocalWaitMs=5000,
                    aggregateInput=INPUT_HASH, aggregateOutput=OUTPUT_HASH,
                    readPhases=[2, 1], publishDeadlineMs=20000,
                    rollback='Restore the verified prior read-only binding and restart only the shared risk writer.')
    require(json.dumps(json.loads(raw), sort_keys=True) == json.dumps(expected, sort_keys=True)
            and digest(payload) == NEW_HASH, 'PLAN_OR_MODULE')


def policy(source, manifest):
    require(digest(source) == POLICY_HASH and digest(manifest) == PLAN_HASH, 'MAINTENANCE_POLICY')
    m = types.ModuleType('verified_maintenance')
    exec(compile(source, 'verified_maintenance', 'exec'), m.__dict__)
    return m, m.config(manifest)


def phase_reads(raw):
    """Derive the overlay locally, only from the byte-pinned private source.

    The four original tuple entries are two light reads, one heavy history
    read, and a local loss latch. Retain the original expressions verbatim.
    Drain both initial requests before retry/continuation. Never race a
    timeout against a still-running request or publish a late snapshot.
    """
    require(digest(raw) == INPUT_HASH, 'WRITER_INPUT')
    lines = raw.decode('utf-8').splitlines(keepends=True)
    require(len(lines) == 169 and all(s.endswith('\r\n') for s in lines), 'WRITER_FORMAT')
    names = lines[85].split('[', 1)[1].split(']', 1)[0].split(', ')
    require(len(names) == 4 and all(re.fullmatch('[A-Za-z]+', n) for n in names), 'READ_NAMES')
    prefix = ('    const riskReadStarted = performance.now();\r\n'
              '    const checkReadAge = () => {\r\n'
              '        if (performance.now() - riskReadStarted >= 20_000) throw new Error("RISK_READ_DEADLINE");\r\n'
              '    };\r\n')
    guard = '    checkReadAge();\r\n'
    batch = ('    const [readA, readB, latch] = await Promise.allSettled([\r\n'
             + lines[86] + lines[87] + lines[89] + lines[90])
    for idx, key in ((0, 'readA'), (1, 'readB'), (3, 'latch')):
        batch += f'    if ({key}.status === "rejected") throw {key}.reason;\r\n'
        batch += f'    const {names[idx]} = {key}.value;\r\n'
    batch += guard + f'    const {names[2]} = await {lines[88].strip().removesuffix(",")};\r\n'
    out = (''.join(lines[:78]) + prefix + ''.join(lines[78:85]) + guard + batch
           + ''.join(lines[91:148]) + guard + ''.join(lines[148:])).encode()
    require(digest(out) == OUTPUT_HASH, 'WRITER_OUTPUT')
    return out


def binding(folder):
    prefix = f'[Service]\nBindReadOnlyPaths={folder.as_posix()}/observation.ts:{MOUNT.as_posix()}\n'
    if folder != PRIOR:
        prefix += f'BindReadOnlyPaths={folder.as_posix()}/aggregate.ts:{AGGREGATE.as_posix()}\n'
    return (prefix + f'ExecStartPre=/usr/bin/sha256sum --status --check {folder.as_posix()}/sha256sums\n').encode()


def sums(folder, sha):
    files = f'{sha}  {folder.as_posix()}/observation.ts\n'
    if folder != PRIOR:
        files += f'{OUTPUT_HASH}  {folder.as_posix()}/aggregate.ts\n'
    return files.encode()


def check_effective_aggregate(m, pid, changed):
    path = Path('/proc')/pid/'root'/AGGREGATE.relative_to('/')
    require(digest(m.trusted(path)) == (OUTPUT_HASH if changed else INPUT_HASH), 'EFFECTIVE_AGGREGATE')


def directory(path):
    st = path.lstat()
    require(stat.S_ISDIR(st.st_mode) and st.st_uid == 0 and not st.st_mode & 0o022
            and path.resolve(strict=True) == path, 'UNTRUSTED_DIRECTORY')


def check_folder(m, folder, sha):
    directory(folder)
    if folder != PRIOR:
        require(digest(m.trusted(folder/'aggregate.ts')) == OUTPUT_HASH, 'AGGREGATE_DIGEST')
    require(digest(m.trusted(folder/'observation.ts')) == sha
            and m.trusted(folder/'sha256sums') == sums(folder, sha), 'OBSERVATION_DIGEST')


def snapshot(m, target):
    directory(BIND.parent)
    directory(STORE)
    check_folder(m, PRIOR, OLD_HASH)
    require(digest(binding(PRIOR)) == OLD_BIND, 'OLD_BINDING')
    phase_reads(m.trusted(AGGREGATE))
    actual = m.trusted(BIND)
    require(actual in (binding(PRIOR), binding(target)), 'UNEXPECTED_BINDING')
    changed = actual == binding(target)
    if changed or os.path.lexists(target):
        check_folder(m, target, NEW_HASH)
    require(digest(m.trusted(BASE)) == '823c0fdde68d0b354b8e6794ea81e916dd70be4944829d2348e30203f42db429'
            and digest(m.trusted(CERT)) == '394ca0095671d4d94a9da4bada3597b4ad25b356a955f3575ba295f364702d6d'
            and digest(m.trusted(MOUNT)) == '259195475f758dac62205723225bd7b381e541e643784cdef9282aa7e215aa63',
            'WRITER_FILES')
    names = m.system('list-units', '--plain', '--no-legend', '--state=active,activating,reloading',
                     'disdex-shared-crypto-risk@*.service').splitlines()
    require([line.split()[0] for line in names if line.split()] == [WRITER], 'UNIQUE_WRITER')
    st = m.props(WRITER, 'FragmentPath,DropInPaths,ActiveState,SubState,MainPID,WorkingDirectory,'
                         'NeedDaemonReload,User,NRestarts')
    pin = m.read(Path('/etc/disdex/runner-pins.json'))['runners']['SHARED_CRYPTO_RISK']
    require(pin['sha'] == SHA and pin['serviceUnit'] == WRITER and st['FragmentPath'] == str(BASE)
            and set(st['DropInPaths'].split()) == {str(CERT), str(BIND)}
            and st['WorkingDirectory'] == str(MOUNT.parents[1]) and st['User'] == 'deploy'
            and st['ActiveState'] == 'active' and st['SubState'] == 'running'
            and st['NeedDaemonReload'] == 'no' and int(st['MainPID']) > 0
            and st['NRestarts'] == '0', 'WRITER_STATE')
    mounted = Path('/proc')/st['MainPID']/'root'/MOUNT.relative_to('/')
    require(digest(m.trusted(mounted)) == (NEW_HASH if changed else OLD_HASH), 'EFFECTIVE_MODULE')
    check_effective_aggregate(m, st['MainPID'], changed)
    return changed, st['MainPID']


def durable(path, data, replace=False):
    with tempfile.NamedTemporaryFile(dir=path.parent, delete=False) as f:
        tmp = Path(f.name)
        f.write(data)
        os.fchmod(f.fileno(), 0o444)
        f.flush()
        os.fsync(f.fileno())
    try:
        if replace:
            os.replace(tmp, path)
        else:
            os.link(tmp, path)
    finally:
        tmp.unlink(missing_ok=True)
    fd = os.open(path.parent, os.O_DIRECTORY | os.O_RDONLY)
    try:
        os.fsync(fd)
    finally:
        os.close(fd)


def prepare(m, target, payload):
    if not os.path.lexists(target):
        # Keep partial writes out of the immutable release path. The checksum
        # must name the final mount source, not the temporary directory.
        with tempfile.TemporaryDirectory(dir=STORE, prefix='.staging-') as temp:
            stage = Path(temp)
            directory(stage)
            durable(stage/'observation.ts', payload)
            durable(stage/'aggregate.ts', phase_reads(m.trusted(AGGREGATE)))
            durable(stage/'sha256sums', sums(target, NEW_HASH))
            require(digest(m.trusted(stage/'aggregate.ts')) == OUTPUT_HASH and
                    digest(m.trusted(stage/'observation.ts')) == NEW_HASH and
                    m.trusted(stage/'sha256sums') == sums(target, NEW_HASH), 'STAGING_DIGEST')
            stage.chmod(0o755)
            require(not os.path.lexists(target), 'TARGET_CHANGED')
            os.rename(stage, target)
            fd = os.open(STORE, os.O_DIRECTORY | os.O_RDONLY)
            try:
                os.fsync(fd)
            finally:
                os.close(fd)
    check_folder(m, target, NEW_HASH)


def transition(m, old, new):
    require(m.trusted(BIND) == binding(old), 'BINDING_DRIFT')
    durable(BIND, binding(new), replace=True)
    m.system('daemon-reload')
    m.system('restart', WRITER)


def check_live(m, cfg, timeout):
    require(m.layout(cfg), 'MAINTENANCE_INCOMPLETE')
    m.verify_effective()
    peers, baseline, _ = m.stable(cfg, timeout)
    require(m.fresh(m.read(m.SHARED/'pending-exposure.json')['updatedAt'], 90), 'PENDING_STALE')
    return peers, baseline


def confirm(m, cfg, target, desired, previous_pid, baseline, started):
    changed, pid = snapshot(m, target)
    require(changed == desired and pid != previous_pid, 'WRITER_RELOAD')
    until = time.monotonic() + 145
    while time.monotonic() < until:
        risk = m.read(m.SHARED/'crypto-daily-risk.json')
        obs = m.read(m.SHARED/'resident-stop-observation.json')
        stop = m.read(m.SHARED/'resident-stop-v4-verification.json')
        if (risk['updatedAt'] > started and obs.get('checkedAt', 0) > started
                and obs.get('runtimeSha') == SHA and obs.get('readOnly') is True
                and obs.get('ok') is True and obs.get('ordersSent') == obs.get('cancelsSent') == 0
                and obs.get('unprotectedCount') == 0 and stop.get('status') == 'HEALTHY'
                and stop.get('venueObservationAt', 0) > started and stop.get('checkedAt', 0) > started):
            require(check_live(m, cfg, 190) == baseline and snapshot(m, target) == (changed, pid),
                    'POSTCHECK_DRIFT')
            return
        time.sleep(3)
    raise ValueError('NEW_PROOF_MISSING')


def root(mode, raw, head, grant, payload, source, manifest):
    import fcntl
    config(raw, payload)
    require(os.geteuid() == 0 and HEX.fullmatch(head) and mode in ('check', 'apply', 'rollback'), 'CONTEXT')
    m, cfg = policy(source, manifest)
    target = STORE/('refresh-'+head)
    lock = m.OPS/'deployment-execution.lock'
    m.trusted(lock)
    with lock.open('rb') as fp:
        def exclusive():
            for _ in range(80):
                try:
                    fcntl.flock(fp, fcntl.LOCK_EX | fcntl.LOCK_NB)
                    return
                except BlockingIOError:
                    time.sleep(0.25)
            raise ValueError('BUSY')

        fcntl.flock(fp, fcntl.LOCK_SH | fcntl.LOCK_NB)
        state, pid = snapshot(m, target)
        # Wait for a fresh independent signed read before token redemption.
        # Leave enough of the short-lived grant for the exclusive preflight.
        baseline = check_live(m, cfg, 185 if mode == 'check' else 50)
        if mode == 'check':
            return 'CONFIG_CURRENT' if state else 'CHECK_READY'
        desired = mode == 'apply'
        require(desired != state, 'NO_CHANGE')
        exclusive()
        require(snapshot(m, target) == (state, pid) and check_live(m, cfg, 12) == baseline, 'PREFLIGHT_DRIFT')
        from disdex_owner_approval import verify
        verify(grant, m.OPS/'owner-approval-public.pem', REPO, head, SCOPE, 'dunamishajime-bit',
               digest(raw), nonce_dir=m.OPS/'nonces', route='GITHUB_ACTIONS', orders_enabled=False)
        if desired:
            prepare(m, target, payload)
        old, new = (PRIOR, target) if desired else (target, PRIOR)
        require(snapshot(m, target) == (state, pid) and check_live(m, cfg, 8) == baseline, 'DRIFT')
        started = m.ms()
        try:
            transition(m, old, new)
            fcntl.flock(fp, fcntl.LOCK_SH)
            confirm(m, cfg, target, desired, pid, baseline, started)
        except BaseException:
            exclusive()
            if m.trusted(BIND) == binding(new):
                failed_pid = m.props(WRITER, 'MainPID')['MainPID']
                rollback_at = m.ms()
                transition(m, new, old)
                fcntl.flock(fp, fcntl.LOCK_SH)
                confirm(m, cfg, target, state, failed_pid, baseline, rollback_at)
            raise
        return 'APPLIED_VERIFIED' if desired else 'ROLLED_BACK'


def redeem(raw, head):
    import urllib.request
    env = os.environ
    class NoRedirect(urllib.request.HTTPRedirectHandler):
        def redirect_request(self, *a, **kw):
            raise ValueError('REDIRECT')
    request_id = env['APPROVAL_ID']
    require(re.fullmatch('[a-f0-9]{8}(?:-[a-f0-9]{4}){3}-[a-f0-9]{12}',request_id), 'ID')
    fields = dict(action='redeem',approval_id=request_id,target_sha=head,plan_sha256=digest(raw),
                  run_id=env['GITHUB_RUN_ID'], operation=OP,scope=SCOPE)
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
    payload = Path('lib/resident-stop-observation.ts').read_bytes()
    source = Path(__file__).with_name('disdex_maintenance_20270101.py').read_bytes()
    manifest = Path('docs/implementation/disdex-maintenance-20270101.json').read_bytes()
    config(raw, payload)
    policy(source, manifest)
    require(digest(raw)==env['PLAN_SHA256'],'PLAN_HASH')
    port = env.get('SSH_PORT') or '22'
    require(port.isdigit() and 1<=int(port)<=65535 and env['HOST']=='professional-dismanager.net', 'SSH')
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
                '\ntry:\n print(root(MODE,RAW,HEAD,GRANT,PAYLOAD,SOURCE,MANIFEST))\n'
                'except Exception as e:\n'
                ' print("HELD",str(e) if re.fullmatch("[A-Z_]{2,42}",str(e)) else type(e).__name__)\n'
                ' sys.exit(1)\n')
            args_line = 'MODE,RAW,HEAD,GRANT,PAYLOAD,SOURCE,MANIFEST='+repr((action,raw,head,token,payload,source,manifest))+'\n'
            # Keep the transport open through both proof windows and rollback.
            p=subprocess.run(args,input=(args_line+script).encode(),capture_output=True,
                             timeout=360 if action=='check' else 1380,env={'PATH':'/usr/bin:/bin'})
            status=p.stdout.decode(errors='replace').strip()
            if re.fullmatch('HELD [A-Za-z_]{2,42}',status):
                print(status,flush=True)
            require(p.returncode==0 and status in {'check':('CHECK_READY','CONFIG_CURRENT'),
                 'apply':('APPLIED_VERIFIED',),'rollback':('ROLLED_BACK',)}[action], 'ROOT_CHECK')
            print(status,flush=True)
            return status
        current = remote('check','')
        if mode!='check':
            require(current == ('CHECK_READY' if mode == 'apply' else 'CONFIG_CURRENT'), 'NO_CHANGE')
            remote(mode,redeem(raw,head))


if __name__=='__main__':
    try:
        dispatch()
    except Exception as exc:
        print('STOP_OBSERVATION_HELD', str(exc) if re.fullmatch('[A-Z_]{2,42}',str(exc)) else type(exc).__name__)
        sys.exit(1)
