import test from 'node:test';import assert from 'node:assert/strict';import {generateKeyPairSync} from 'node:crypto';
import {issueIdleR26OperationalCertificate,type IdleOperationalIssueInput} from '../lib/idle-r26-operational-issuer';
import {IDLE_R26_OPERATIONAL_SOURCE_FILES,verifyIdleR26OperationalSignature} from '../lib/idle-r26-operational-certificate';
const pair=generateKeyPairSync('ed25519'),priv=pair.privateKey.export({format:'pem',type:'pkcs8'}).toString(),pub=pair.publicKey.export({format:'pem',type:'spki'}).toString();
const now=1800000000000;
const input:IdleOperationalIssueInput={runtimeSha:'a'.repeat(40),controlPlaneSha:'b'.repeat(40),goalId:'8f987580-4c83-4838-b18f-92c4c2f256bf',planSha256:'c'.repeat(64),candidateCiRunId:'123',rootRunId:'456',
 sourceFiles:Object.fromEntries(IDLE_R26_OPERATIONAL_SOURCE_FILES.map(p=>[p,'d'.repeat(64)])),verifierSha256:'e'.repeat(64),ddGuardSha256:'f'.repeat(64),
 observations:[1,2,3].map(i=>({observedAt:now-1000+i,positions:0,orders:0})),now};
test('Root issuer signs the actual operational contract without certifying research or hard DD',()=>{
 const c=issueIdleR26OperationalCertificate(input,priv,pub);
 verifyIdleR26OperationalSignature(c,pub,{runtimeSha:input.runtimeSha,planSha256:input.planSha256,goalId:input.goalId},now);
 assert.equal(c.research.historicalBtCertification,'NOT_CERTIFIED');assert.equal(c.research.maxDrawdown30Guaranteed,false);
 assert.equal(c.safeguardProfile.sharedDailyLossPct,7.5);
 assert.throws(()=>verifyIdleR26OperationalSignature({...c,ddGuardSha256:'0'.repeat(64)},pub,{runtimeSha:input.runtimeSha,planSha256:input.planSha256,goalId:input.goalId},now),/SIGNATURE_INVALID/);
});
test('missing stale repeated nonflat samples, wrong key and missing source cannot issue',()=>{
 for(const observations of [input.observations.slice(0,2),input.observations.map(x=>({...x,observedAt:now-999})),input.observations.map(x=>({...x,positions:1})),input.observations.map(x=>({...x,observedAt:now-130000}))]){
  assert.throws(()=>issueIdleR26OperationalCertificate({...input,observations},priv,pub),/READS_REQUIRED/);
 }
 assert.throws(()=>issueIdleR26OperationalCertificate({...input,sourceFiles:{}},priv,pub),/SOURCE_MANIFEST_INVALID/);
 const wrong=generateKeyPairSync('ed25519').publicKey.export({format:'pem',type:'spki'}).toString();
 assert.throws(()=>issueIdleR26OperationalCertificate(input,priv,wrong),/SIGNATURE_INVALID/);
});
