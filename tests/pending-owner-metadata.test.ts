import assert from 'node:assert/strict';
import test from 'node:test';
import {pendingV4WorkerPid,validatePendingPinMetadata} from '../lib/disdex-pending-owner-evidence';
test('only the root-owned canonical pin authority is usable for ownership reconciliation',()=>{
 const good={uid:0,mode:0o644,regular:true,symlink:false,parentUid:0,parentMode:0o755,parentDirectory:true,parentSymlink:false};
 assert.doesNotThrow(()=>validatePendingPinMetadata(good));
 for(const change of [{uid:1000},{mode:0o664},{symlink:true},{parentUid:1000},{parentMode:0o775},{parentSymlink:true}]){
  assert.throws(()=>validatePendingPinMetadata({...good,...change}),/PIN_FILE_UNTRUSTED/);
 }
});

test('attests only the exact V4 tsx launcher, heartbeat worker and shared systemd cgroup',()=>{
 const sha='a'.repeat(40),unit='disdex-v12-v4@'+sha+'.service',cwd='/home/deploy/disdex-trading/releases/'+sha;
 const tsxDist=cwd+'/node_modules/tsx/dist',launcher=cwd+'/node_modules/.bin/tsx';
 const command=(args:string[])=>args.join('\0')+'\0';
 const group='0::/system.slice/'+unit+'\n',script='scripts/v12-v4-production-runner.ts';
 const shared={directory:cwd,uid:1000,group,executable:'/usr/bin/node'};
 const main={...shared,pid:27,parentPid:1,command:command(['node',launcher,script,'--daemon'])};
 const worker={...shared,pid:28,parentPid:27,command:command(['/usr/bin/node','--require',tsxDist+'/preflight.cjs',
  '--import','file://'+tsxDist+'/loader.mjs',script,'--daemon'])};
 const fixture={unit,cwd,uid:1000,main,worker,tsxDist};
 assert.equal(pendingV4WorkerPid(fixture),28);
 for(const patch of [{parentPid:29},{group:'0::/system.slice/other.service'},{uid:1001},
  {executable:'/tmp/node'},{command:worker.command.replace('loader.mjs','other.mjs')}]){
  assert.throws(()=>pendingV4WorkerPid({...fixture,worker:{...worker,...patch}}),/V4_RUNTIME_UNVERIFIED/);
 }
 assert.throws(()=>pendingV4WorkerPid({...fixture,worker:undefined}),/V4_RUNTIME_UNVERIFIED/);
 assert.equal(pendingV4WorkerPid({...fixture,worker:undefined,main:{...main,command:command(['/usr/bin/node',
  '--import',cwd+'/node_modules/tsx/dist/loader.mjs',cwd+'/'+script,'--daemon'])}}),27);
});
