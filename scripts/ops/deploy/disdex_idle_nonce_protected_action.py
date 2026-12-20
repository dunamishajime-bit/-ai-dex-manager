"""Transport an exact protected IDLE recovery through the approved production workflow."""
import json
import os
from pathlib import Path
import re
from selectors import DefaultSelector, EVENT_READ
import shlex
import subprocess
import sys
import tempfile
import time
from urllib.error import HTTPError

from disdex_aster_capacity_joint_approval import BUNDLE_GOAL, CHARTERS
from disdex_aster_capacity_root_action import bridge_failure_reason
from disdex_idle_nonce_protected_recovery import APPLIED, COUNTERS, PREFLIGHT, READY, RECOVERED, SOURCE, validate_plan
from disdex_v4_budget_repair_action import claim_with_verified_retry
from disdex_v4_scoped_certification_action import HOST, REPO, api_json, check, hash_bytes, private_write, read_regular, require, verify_runtime_ci

EXECUTOR = 'disdex_idle_nonce_protected_recovery.py'


def transact(command, mode, sign):
    staged = applied = final = False
    with subprocess.Popen(command, stdin=subprocess.PIPE, stdout=subprocess.PIPE, bufsize=0) as process:
        try:
            with DefaultSelector() as selector:
                selector.register(process.stdout, EVENT_READ)
                pending = b''
                deadline = time.monotonic() + 960
                while time.monotonic() < deadline:
                    if not selector.select(5):
                        continue
                    chunk = os.read(process.stdout.fileno(), 16384)
                    if not chunk:
                        break
                    pending += chunk
                    require(len(pending) <= 65536, 'IDLE_NONCE_RECEIPT_TOO_LARGE')
                    while b'\n' in pending:
                        line, pending = pending.split(b'\n', 1)
                        row = json.loads(line)
                        require(isinstance(row, dict) and row.get('sourceSha') == SOURCE
                                and all(type(row.get(key)) is int and row[key] == value for key, value in COUNTERS.items()),
                                'IDLE_NONCE_ROOT_RECEIPT_INVALID')
                        phase = row['status']
                        if phase == READY and mode == 'execute' and not any((staged, applied, final)):
                            process.stdin.write(sign().encode('ascii') + b'\n')
                            staged = True
                        elif phase == RECOVERED and staged and not (applied or final):
                            applied = True
                        elif phase == APPLIED and staged and applied and not final:
                            require(len(row['cycles']) == 3 and row['cycles'] == sorted(set(row['cycles']))
                                    and type(row['pid']) is int and row['pid'] > 0,
                                    'IDLE_NONCE_CYCLE_RECEIPT_INVALID')
                            final = True
                        elif phase == PREFLIGHT and mode == 'preflight' and not any((staged, applied, final)):
                            final = True
                        else:
                            raise ValueError('IDLE_NONCE_ROOT_RECEIPT_SEQUENCE')
                        print(json.dumps(row, sort_keys=True), flush=True)
            require(process.wait(timeout=15) == 0 and final and not pending, 'IDLE_NONCE_ROOT_TRANSACTION_FAILED')
        finally:
            if process.poll() is None:
                process.stdin.close()
                try:
                    process.wait(timeout=120)
                except subprocess.TimeoutExpired:
                    process.terminate()
                    process.wait(timeout=15)


def main(env):
    require(tuple(env.get(key) for key in ('GITHUB_REPOSITORY', 'GITHUB_REF', 'GITHUB_ACTOR', 'GITHUB_EVENT_NAME'))
            == (REPO, 'refs/heads/master', 'dunamishajime-bit', 'workflow_dispatch'),
            'IDLE_NONCE_PROTECTED_WORKFLOW_REQUIRED')
    candidate = check(env['IDLE_CONTROL_SHA'], r'[a-f0-9]{40}', 'IDLE_NONCE_CANDIDATE_INVALID')
    run = check(env['GITHUB_RUN_ID'], r'[0-9]{1,20}', 'IDLE_NONCE_RUN_INVALID')
    ci = check(env['IDLE_CONTROL_CI'], r'[0-9]{1,20}', 'IDLE_NONCE_CI_INVALID')
    mode = check(env['IDLE_MODE'], r'preflight|execute', 'IDLE_NONCE_MODE_INVALID')
    require(subprocess.check_output(['git', 'rev-parse', 'HEAD'], text=True).strip() == candidate
            and env['IDLE_VPS_HOST'] == HOST, 'IDLE_NONCE_PROTECTED_SOURCE_INVALID')
    verify_runtime_ci(env['GITHUB_TOKEN'], ci, candidate)
    verify_runtime_ci(env['GITHUB_TOKEN'], '50285942528', SOURCE)
    root = Path.cwd()
    plan_path = root / 'docs/implementation/idle-nonce-protected-recovery/plan.json'
    plan_raw = read_regular(plan_path)
    plan = json.loads(plan_raw)
    validate_plan(plan)
    campaign_path = root / 'docs/implementation/goal-campaigns' / (BUNDLE_GOAL + '.json')
    campaign_raw = read_regular(campaign_path)
    campaign = json.loads(campaign_raw)
    plan_hash, campaign_hash = hash_bytes(plan_raw), hash_bytes(campaign_raw)
    charter = CHARTERS[BUNDLE_GOAL]
    require(campaign.get('runtimeSourceSha') == SOURCE and campaign.get('ordersEnabled') is True
            and campaign.get('executionPlanSha256') == plan_hash and campaign.get('goalFingerprint') == charter['fingerprint']
            and all(campaign.get(key) == charter[key] for key in ('kind', 'operation', 'scope', 'subject')),
            'IDLE_NONCE_OWNER_CAMPAIGN_MISMATCH')
    stage_files = [plan_path]
    manifest = plan['executorsSha256']
    require(EXECUTOR in manifest and len(manifest) <= 40, 'IDLE_NONCE_EXECUTOR_SET_INVALID')
    deploy = root / 'scripts/ops/deploy'
    for name, expected in manifest.items():
        check(name, r'disdex_[a-z0-9_]+\.py', 'IDLE_NONCE_EXECUTOR_NAME_INVALID')
        path = deploy / name
        require(hash_bytes(read_regular(path)) == expected, 'IDLE_NONCE_EXECUTOR_HASH_INVALID')
        stage_files.append(path)

    def bridge(action, **fields):
        try:
            result = api_json(f'https://{HOST}/api/system/deploy-approval', env['IDLE_OWNER_BRIDGE'],
                              {'action': action, 'goal_id': BUNDLE_GOAL, **fields})
        except HTTPError as error:
            raise ValueError('IDLE_NONCE_' + bridge_failure_reason(error).removeprefix('CAPACITY_')) from None
        require(result.get('ok') is True, 'IDLE_NONCE_OWNER_BRIDGE_FAILED')
        return result

    approval = bridge('get_goal_status')['approval']
    require(approval.get('goal') == charter and approval.get('status') == 'APPROVED'
            and not approval.get('goalActiveClaim'), 'IDLE_NONCE_OWNER_GOAL_NOT_READY')
    claimed = False

    def sign():
        nonlocal claimed
        request = dict(ci_run_id=ci, target_sha=candidate, plan_sha256=campaign_hash,
                       execution_plan_sha256=plan_hash, run_id=run, orders_enabled=True)
        try:
            result = claim_with_verified_retry(bridge, request, charter, already_claimed=False)
            claimed = True
        except Exception:
            claim = bridge('get_goal_status')['approval'].get('goalActiveClaim') or {}
            claimed = claim.get('runId') == run
            raise
        require(result.get('candidateSha') == candidate and result.get('runId') == run
                and result.get('signedPlanSha256') == plan_hash and result.get('ordersEnabled') is True,
                'IDLE_NONCE_OWNER_SIGNATURE_SCOPE_INVALID')
        return check(result.get('token'), r'[A-Za-z0-9+/]{1,16382}={0,2}', 'IDLE_NONCE_OWNER_TOKEN_INVALID')

    with tempfile.TemporaryDirectory(prefix='disdex-idle-nonce-') as directory:
        local = Path(directory)
        private_write(local / 'key', env['IDLE_VPS_KEY'])
        private_write(local / 'hosts', env['IDLE_VPS_KNOWN_HOSTS'])
        port = check(env.get('IDLE_VPS_PORT') or '22', r'[0-9]{1,5}', 'IDLE_NONCE_PORT_INVALID')
        require(0 < int(port) < 65536, 'IDLE_NONCE_PORT_INVALID')
        options = ['-i', str(local / 'key'), '-o', 'IdentitiesOnly=yes', '-o', 'BatchMode=yes',
                   '-o', 'StrictHostKeyChecking=yes', '-o', f'UserKnownHostsFile={local / "hosts"}',
                   '-o', 'ConnectTimeout=12']
        host = 'root@' + HOST
        ssh = ['ssh', '-T', '-p', port, *options, host]
        stage = subprocess.check_output([*ssh, 'mktemp -d /tmp/disdex-idle-nonce.XXXXXXXX'], text=True).strip()
        check(stage, r'/tmp/disdex-idle-nonce\.[A-Za-z0-9]{8}', 'IDLE_NONCE_ROOT_STAGE_INVALID')
        paths = [stage + '/' + file.name for file in stage_files]
        ok = False
        try:
            subprocess.run(['scp', '-q', '-P', port, *options, *map(str, stage_files), host + ':' + stage + '/'],
                           check=True, timeout=65)
            subprocess.run([*ssh, shlex.join(['chmod', '0400', *paths])], check=True, timeout=25)
            root_command = shlex.join(['python3', '-B', stage + '/' + EXECUTOR, candidate, run, ci, campaign_hash, mode])
            transact([*ssh, root_command], mode, sign)
            ok = True
        finally:
            if claimed:
                finished = bridge('finish_goal_release', run_id=run, outcome='success' if ok else 'failure', final=False)
                require(finished.get('status') == 'APPROVED', 'IDLE_NONCE_OWNER_PURPOSE_NOT_RELEASED')
            if ok or not claimed:
                subprocess.run([*ssh, shlex.join(['rm', '-f', '--', *paths])], check=True, timeout=25)
                subprocess.run([*ssh, shlex.join(['rmdir', '--', stage])], check=True, timeout=25)


if __name__ == '__main__':
    try:
        main(os.environ)
    except Exception as error:
        reason = str(error)
        sys.exit(reason if re.fullmatch(r'[A-Z][A-Z_0-9:]{3,125}', reason) else 'IDLE_NONCE_PROTECTED_ACTION_FAILED')
