/** Protected Root readback for an exact V4 scoped HOLD issuance request. */
import {execFileSync} from "node:child_process";
import {createHash,randomUUID} from "node:crypto";
import {constants} from "node:fs";
import {lstat,mkdir,mkdtemp,open,readFile,realpath,rename,rm,unlink} from "node:fs/promises";
import {basename,dirname,join,resolve} from "node:path";
import {pathToFileURL} from "node:url";
import {AsterV3Client} from "../../../lib/aster-v3-client";
import {FileAccountOrderLock} from "../../../lib/disdex-account-order-lock";
import {prepareV4ScopedHoldIssuance} from "../../../lib/v12-v4-scoped-hold-issuance";
import {readV4ScopedHoldBytes,validateV4ScopedHoldBinding} from "../../../lib/v12-v4-scoped-hold-evidence";
import {createV4EvidenceFetch} from "../../../lib/v12-v4-monitor-only";
import {readV4ProductionCertificate,V4_PRODUCTION_CERT_PATH,V4_SHARED_EXECUTION_EVIDENCE_PATHS} from "../../../lib/v12-v4-certified-gates";
import {V4_REFRESH_COMMIT_PATH} from "../../../lib/v12-v4-refresh-commit";
import {readV4TimeStopApproval,v4TimeStopApprovalPathForSha} from "../../../lib/v12-v4-time-stop-approval";
import {runnerOrderPermitPath,RUNNER_ORDER_PERMIT_ROOT} from "../../../lib/runner-order-permit";
import {commitV4ScopedProofs,V4_SCOPED_PUBLICATION_KEYS,type V4ScopedPublicationKey} from "../../../lib/v12-v4-scoped-hold-publication";
import {assessV4ProofTick,bindV4IsolatedMonitor,isolatedSessionStart,waitForIsolatedAccountLock} from "./disdex-v4-isolated-proof-monitor";
import {readIsolatedRenewalToken} from "./disdex-v4-isolated-proof-renewal";

const TRANSACTIONS = "/var/lib/disdex/unified-deploy/v4-scoped-hold/transactions";
const OWNER_KEY = "/var/lib/disdex/unified-deploy/owner-approval-public.pem";
const RUNTIME_DIR = "/var/lib/disdex/shared";
const RUNTIME_PATHS = {DISDEX_V4_DYNAMIC_SHARED_RISK_PATH:join(RUNTIME_DIR,"crypto-daily-risk.json"),
  DISDEX_V4_DYNAMIC_MARGIN_PATH:join(RUNTIME_DIR,"margin-risk/guard-live.json"),
  DISDEX_V4_DYNAMIC_PENDING_PATH:join(RUNTIME_DIR,"pending-exposure.json")};
const RUNNERS = ["FET_BRK48_RESIDUAL","IDLE_PRIORITY_SHORT","PENGU_V8","QUALITY102_CAUSAL_V1","V12_V4","V52"];
const sha256 = (bytes: Buffer | string) => createHash("sha256").update(bytes).digest("hex");
const fail = (reason: string): never => { throw Error(`V4_SCOPED_ROOT_PREFLIGHT_${reason}`); };
const jsonBytes = (value:unknown) => Buffer.from(JSON.stringify(value,null,2)+"\n");
const missing = (error:unknown) => (error as NodeJS.ErrnoException)?.code === "ENOENT";
const systemctl = (...args:string[]) => execFileSync("/usr/bin/systemctl",args,{encoding:"utf8",timeout:8000,stdio:["ignore","pipe","pipe"]}).trim();

async function rootFile(path: string, maxBytes = 256*1024) {
  const handle = await open(path,constants.O_RDONLY|constants.O_NOFOLLOW|constants.O_NONBLOCK);
  try {
    const stat = await handle.stat();
    if (!stat.isFile() || stat.uid !== 0 || (stat.mode & 0o022) !== 0 || stat.size < 1 || stat.size > maxBytes) fail("ROOT_ARTIFACT");
    return await handle.readFile();
  } finally { await handle.close(); }
}

async function assertRootDirectory(path: string) {
  const stat = await lstat(path);
  if (!stat.isDirectory() || stat.uid !== 0 || (stat.mode & 0o022) !== 0 || await realpath(path) !== path) fail("ROOT_DIRECTORY");
}

async function absent(path:string) {
  try { await lstat(path); return false; } catch (error) { if (missing(error)) return true; throw error; }
}

async function monitorIdentity(sha:string,release:string) {
  const unit = `disdex-v12-v4@${sha}.service`;
  const listed = systemctl("list-units","--type=service","--state=active,activating,reloading","--plain","--no-legend","disdex-v12-v4*.service");
  if (listed.split(/\r?\n/).filter(Boolean).map(row => row.split(/\s+/)[0]).join("|") !== unit
      || systemctl("show",unit,"--property=ActiveState","--value") !== "active"
      || systemctl("show",unit,"--property=WorkingDirectory","--value") !== release) fail("MONITOR_UNIT_IDENTITY");
  const pid = systemctl("show",unit,"--property=MainPID","--value");
  if (!/^[1-9][0-9]*$/.test(pid)) fail("MONITOR_PID");
  const cmdline = (await readFile(`/proc/${pid}/cmdline`,"utf8")).split("\0");
  const env = Object.fromEntries((await readFile(`/proc/${pid}/environ`,"utf8")).split("\0").filter(row => row.includes("="))
    .map(row => [row.slice(0,row.indexOf("=")),row.slice(row.indexOf("=")+1)]));
  const proc = await readFile(`/proc/${pid}/status`,"utf8");
  const gid = Number(proc.match(/^Gid:\s+\d+\s+(\d+)/m)?.[1]);
  if (!Number.isSafeInteger(gid) || gid <= 0 || !cmdline.includes("--monitor-only")
      || env.V12_V4_OPERATION_MODE !== "MONITOR_ONLY" || env.V12_V4_ORDERS_ENABLED !== "false"
      || env.DISDEX_RELEASE_SHA !== sha || env.DISDEX_RELEASE_ROOT !== release
      || systemctl("show",unit,"--property=MainPID","--value") !== pid) fail("MONITOR_RUNTIME_IDENTITY");
  return {unit,pid,gid,env};
}

async function isolatedMonitorIdentity(sha:string,release:string,previous:string) {
  if (!/^[a-f0-9]{40}$/.test(previous) || previous === sha) return fail("ISOLATED_MONITOR_SHA");
  const unit=`disdex-v12-v4-monitor@${sha}.service`, old=`disdex-v12-v4@${previous}.service`;
  const active=systemctl("list-units","--type=service","--state=active,activating,reloading",
    "--plain","--no-legend","disdex-v12-v4*.service").split(/\r?\n/).filter(Boolean).map(row=>row.split(/\s+/)[0]);
  if (systemctl("show",unit,"--property=ActiveState","--value") !== "active"
      || systemctl("show",unit,"--property=WorkingDirectory","--value") !== release
      || systemctl("show",old,"--property=WorkingDirectory","--value") !== `/home/deploy/disdex-trading/releases/${previous}`)
    return fail("ISOLATED_MONITOR_UNIT_IDENTITY");
  const pid=systemctl("show",unit,"--property=MainPID","--value");
  const oldPid=systemctl("show",old,"--property=MainPID","--value");
  if (!/^[1-9][0-9]*$/.test(pid)) return fail("ISOLATED_PROCESS_SET");
  const oldState=systemctl("show",old,"--property=ActiveState","--value");
  const stopped = oldState === "failed" ? {
    oldResult: systemctl("show",old,"--property=Result","--value"),
    oldExitStatus: systemctl("show",old,"--property=ExecMainStatus","--value"),
  } : {};
  const cmdline=(await readFile(`/proc/${pid}/cmdline`,"utf8")).split("\0").filter(Boolean);
  const env=Object.fromEntries((await readFile(`/proc/${pid}/environ`,"utf8")).split("\0").filter(row=>row.includes("="))
    .map(row=>[row.slice(0,row.indexOf("=")),row.slice(row.indexOf("=")+1)]));
  const status=await readFile(`/proc/${pid}/status`,"utf8");
  const gid=Number(status.match(/^Gid:\s+\d+\s+(\d+)/m)?.[1]);
  const uid=Number(status.match(/^Uid:\s+\d+\s+(\d+)/m)?.[1]);
  if (!Number.isSafeInteger(gid) || gid <= 0 || !Number.isSafeInteger(uid) || uid <= 0) return fail("ISOLATED_MONITOR_USER");
  return {...bindV4IsolatedMonitor({current:previous,next:sha,active,pid,oldPid,oldState,...stopped,cmdline,env}),gid,uid,env};
}

async function collectIsolatedMonitorProof(anchor:Awaited<ReturnType<typeof isolatedMonitorIdentity>>,
  current:()=>Promise<void>, started:number, deadline:number) {
  const times:number[]=[];
  while (Date.now()+15_000 < deadline) {
    await current();
    try {
      if (await realpath(anchor.tickPath) !== anchor.tickPath) return fail("ISOLATED_TICK_PATH");
      const handle=await open(anchor.tickPath,constants.O_RDONLY|constants.O_NOFOLLOW|constants.O_NONBLOCK);
      try {
        const info=await handle.stat();
        if (!info.isFile() || info.uid !== anchor.uid || (info.mode & 0o022) !== 0 || info.size < 1 || info.size > 32768)
          return fail("ISOLATED_TICK_FILE");
        const tick=assessV4ProofTick(JSON.parse(await handle.readFile("utf8")),anchor,started,times.at(-1)??0,Date.now());
        if (tick !== null) times.push(tick);
      } finally { await handle.close(); }
    } catch(error) { if (!missing(error)) throw error; }
    if (times.length === 3) return times;
    await new Promise<void>(done=>setTimeout(done,3000));
  }
  return fail("ISOLATED_MONITOR_THREE_TICKS_REQUIRED");
}

async function syncDirectory(path:string) {
  const directory = await open(path,constants.O_RDONLY|constants.O_DIRECTORY);
  try { await directory.sync(); } finally { await directory.close(); }
}

async function newFile(path:string,data:Buffer,gid:number,mode:number) {
  const handle = await open(path,constants.O_WRONLY|constants.O_CREAT|constants.O_EXCL|constants.O_NOFOLLOW,0o600);
  try { await handle.writeFile(data); await handle.chown(0,gid); await handle.chmod(mode); await handle.sync(); }
  finally { await handle.close(); }
}

export function bindV4ScopedBundle(bundleBytes: Buffer,holdBytes: Buffer,sourceSha: string) {
  const plan = JSON.parse(bundleBytes.toString("utf8"));
  if (plan?.schema !== "STABLE4_RUNNER_BUNDLE_MANIFEST_V1" || plan.sourceSha !== sourceSha
      || plan.scope !== "STABLE4_SCOPED_RUNNERS" || plan.ordersEnabled !== true
      || plan.operation !== "STABLE4_RUNNERS_SCOPED_ORDER_ENABLE_BUNDLE" || plan.safety?.globalHold !== "must_remain_active"
      || plan.safety?.residentStop !== "preserve" || plan.safety?.h48 !== "separate_exact_scope"
      || !Array.isArray(plan.runners) || plan.runners.length !== RUNNERS.length
      || !RUNNERS.every(runner => plan.runners.filter((row: {runner: string}) => row?.runner === runner).length === 1)) fail("BUNDLE");
  const v4 = plan.runners.find((row: {runner: string}) => row.runner === "V12_V4");
  if (v4.sourceSha !== sourceSha || v4.scope !== "V12_V4" || v4.operation !== "V12_V4_SCOPED_ORDER_ENABLE"
      || typeof v4.planSha256 !== "string" || !/^[a-f0-9]{64}$/.test(v4.planSha256)) fail("V4_CHILD_PLAN");
  return {killSwitchSha256:sha256(holdBytes),bundlePlanSha256:sha256(bundleBytes),runnerPlanSha256:v4.planSha256 as string};
}

async function main() {
  if (process.getuid?.() !== 0 || process.argv.length !== 6) fail("ROOT_AND_EXACT_ARGS_REQUIRED");
  const [mode,sourceSha,approvalSourceSha,requestId] = process.argv.slice(2);
  const publish = mode === "--publish-certificates";
  const isolated = mode === "--prepare-isolated-certificates";
  if (!publish && !isolated && mode !== "--preflight-readonly") fail("MODE");
  if (![sourceSha,approvalSourceSha].every(sha => /^[a-f0-9]{40}$/.test(sha))
      || !/^[a-f0-9]{32}$/.test(requestId)) fail("IDENTITY");
  const packet = join(TRANSACTIONS,requestId);
  await assertRootDirectory(TRANSACTIONS);
  await assertRootDirectory(packet);
  const release = `/home/deploy/disdex-trading/releases/${sourceSha}`;
  const collector = join(release,"scripts/ops/root/disdex-v4-dynamic-evidence-refresh.ts");
  if (resolve(process.cwd()) !== release || await realpath(release) !== release
      || (await rootFile(join(release,".disdex-release-sha"),128)).toString("utf8").trim() !== sourceSha) fail("RELEASE_BINDING");
  const [planBytes,bundleBytes,token,publicPem,routeSourceParity,v4ExecutionTests,collectorBytes] = await Promise.all([
    rootFile(join(packet,"plan.json")),rootFile(join(packet,"bundle-plan.json")),rootFile(join(packet,"owner.token"),16384),
    rootFile(OWNER_KEY,16384),rootFile(join(packet,"route-source-parity.json")),rootFile(join(packet,"v4-execution-tests.json")),
    rootFile(collector),
  ]);
  const plannedBinding = validateV4ScopedHoldBinding(JSON.parse(planBytes.toString("utf8")).scopedHold);
  const holdBytes = await readV4ScopedHoldBytes(plannedBinding);
  const binding = bindV4ScopedBundle(bundleBytes,holdBytes,sourceSha);
  const prepare = (ownerSignedToken:string) => prepareV4ScopedHoldIssuance({planBytes,sourceSha,approvalSourceSha,now:Date.now(),ownerSignedToken,
    trustedOwnerPublicPem:publicPem,holdBytes,staticEvidence:{routeSourceParity,v4ExecutionTests},bundleBinding:binding,
    collectorSha256:sha256(collectorBytes)});
  let issuance = prepare(token.toString("ascii").trim());
  if (publish && !issuance.previousSha256) fail("PUBLISH_PLAN_REQUIRED");
  // The existing immutable overlay producer owns the API budget, signed GET and
  // runtime reconciliations. Confirm its bytes against the plan packet before import.
  if (await realpath(collector) !== collector) fail("COLLECTOR_PATH");
  const refresh = await import(pathToFileURL(collector).href);
  refresh.validateV4RefreshLease({lease:issuance.lease,sha:sourceSha});
  for (const [name,path] of Object.entries(RUNTIME_PATHS)) {
    if (process.env[name] && process.env[name] !== path) fail("SHARED_RUNTIME_PATH");
  }
  const bundle=JSON.parse(bundleBytes.toString("utf8"));
  const previous=bundle.runners.find((row:{runner:string})=>row.runner==="V12_V4").previousSourceSha as string;
  if (isolated && (bundle.preparationOnly !== true || !issuance.previousSha256
      || Object.values(issuance.previousSha256).some(digest=>digest !== null))) fail("ISOLATED_PLAN_REQUIRED");
  const anchor=isolated ? await isolatedMonitorIdentity(sourceSha,release,previous) : undefined;
  const monitor=anchor ?? await monitorIdentity(sourceSha,release);
  const assertMonitorCurrent = async () => {
    if (anchor) {
      const observed=await isolatedMonitorIdentity(sourceSha,release,previous);
      if (observed.pid !== anchor.pid || observed.oldPid !== anchor.oldPid) fail("ISOLATED_PROCESS_CHANGED");
      if (Date.now() >= issuance.lease.approvalExpiresAt*1000) fail("TOKEN_EXPIRED");
      await readV4ScopedHoldBytes(binding);
    }
  };
  const times=anchor ? await collectIsolatedMonitorProof(anchor,assertMonitorCurrent,
    isolatedSessionStart(process.env.DISDEX_V4_ISOLATED_PROOF_STARTED_AT_MS,issuance.lease.approvalIssuedAt,Date.now()),
    issuance.lease.approvalExpiresAt*1000) : [];
  if(anchor){
    await assertMonitorCurrent();
    console.log(JSON.stringify({status:"V4_ISOLATED_READY_FOR_FRESH_SIGNATURE"}));
    const renewed=prepare(await readIsolatedRenewalToken(process.stdin));
    if(renewed.lease.approvalNonceDigest===issuance.lease.approvalNonceDigest)fail("RENEWAL_NOT_FRESH");
    issuance=renewed;
    refresh.validateV4RefreshLease({lease:issuance.lease,sha:sourceSha});
    await assertMonitorCurrent();
  }
  const {env} = monitor;
  refresh.assertV4RefreshRateBudget(env.DISDEX_ASTER_GLOBAL_RATE_BUDGET_PATH,env.DISDEX_ASTER_RATE_BUDGET_PROXY_SOCKET,sourceSha);
  // Aster's shared rate budget reads these two service settings from the process.
  process.env.DISDEX_ASTER_GLOBAL_RATE_BUDGET_PATH = env.DISDEX_ASTER_GLOBAL_RATE_BUDGET_PATH;
  process.env.DISDEX_ASTER_RATE_BUDGET_PROXY_SOCKET = env.DISDEX_ASTER_RATE_BUDGET_PROXY_SOCKET;
  const client = new AsterV3Client({baseUrl:env.ASTER_FUTURES_BASE_URL,userAddress:env.ASTER_USER_ADDRESS,
    privateKey:env.ASTER_API_PRIVATE_KEY as `0x${string}` | undefined,requestTimeoutMs:10000,
    readOnlyRateLimitMaxRetries:0,fetchImpl:createV4EvidenceFetch(fetch)});
  const lock = new FileAccountOrderLock(join(RUNTIME_DIR,"account-order.lock"),120000,join(RUNTIME_DIR,"pending-exposure.json"));
  const acquire = () => lock.acquire("V4_SCOPED_CERTIFICATE_PREFLIGHT","ASTER_FUTURES");
  const lease = anchor
    ? await waitForIsolatedAccountLock(acquire,assertMonitorCurrent,issuance.lease.approvalExpiresAt*1000)
    : await acquire();
  if (!lease) return fail("ACCOUNT_LOCK_BUSY");
  try {
    const now = Date.now();
    const evidencePayloads = await refresh.collectV4DynamicEvidence({sha:sourceSha,client,now,
      runtime:await refresh.readRuntimeSnapshot(binding),scopedHold:binding});
    const evidenceSha256 = Object.fromEntries(Object.entries(evidencePayloads).map(([key,value]) =>
      [key,sha256(JSON.stringify(value,null,2)+"\n")]));
    refresh.assertHealthyV4DynamicRuntime(await refresh.readRuntimeSnapshot(binding),Date.now(),binding);
    const {capturedAt,refreshGeneration} = evidencePayloads.signedAsterAccount;
    const commit = {schema:"disdex-v4-dynamic-evidence-commit/v1",sha:sourceSha,
      scope:issuance.lease.scope,authorizesTrading:false,ordersEnabled:false,capturedAt,refreshGeneration,
      leaseId:issuance.lease.leaseId,planSha256:issuance.lease.planSha256,leaseApprovedAt:issuance.lease.approvedAt,
      leaseExpiresAt:issuance.lease.expiresAt,evidenceSha256,evidencePayloads};
    const certificate = issuance.buildCertificate(commit,await readV4ScopedHoldBytes(binding),Date.now());
    if (anchor) {
      await assertMonitorCurrent();
      const permit=runnerOrderPermitPath(sourceSha,"V12_V4");
      const activation=join(RUNNER_ORDER_PERMIT_ROOT,"bundles",`${binding.bundlePlanSha256}.active.json`);
      if (!(await absent(permit)) || !(await absent(activation))) return fail("ORDER_AUTHORITY_ALREADY_EXISTS");
      const privateRoot=join(dirname(TRANSACTIONS),"prepared-proofs");
      await assertRootDirectory(dirname(TRANSACTIONS));
      await mkdir(privateRoot,{mode:0o700}).catch(error=>{if ((error as NodeJS.ErrnoException).code !== "EEXIST") throw error;});
      await assertRootDirectory(privateRoot);
      if ((await lstat(privateRoot)).mode & 0o077) return fail("ISOLATED_PROOF_PRIVATE_ROOT");
      const destination=join(privateRoot,`${sourceSha}-${requestId}`);
      if (!(await absent(destination))) return fail("ISOLATED_PROOF_ALREADY_PREPARED");
      const temporary=await mkdtemp(join(privateRoot,".proof-"));
      const documents:Record<V4ScopedPublicationKey,Buffer>={
        routeSourceParity,v4ExecutionTests,establishedAsterOrders:jsonBytes(evidencePayloads.establishedAsterOrders),
        signedAsterAccount:jsonBytes(evidencePayloads.signedAsterAccount),sharedRiskAndPeers:jsonBytes(evidencePayloads.sharedRiskAndPeers),
        refreshCommit:jsonBytes(commit),refreshLease:jsonBytes(issuance.lease),time37:jsonBytes(issuance.time37),
        certificate:jsonBytes(certificate),
      };
      try {
        for (const key of V4_SCOPED_PUBLICATION_KEYS) await newFile(join(temporary,key+".json"),documents[key],0,0o400);
        const receipt={status:"V4_ISOLATED_TIME37_CERTIFICATES_PREPARED",sourceSha,approvalSourceSha,
          issuancePlanSha256:sha256(planBytes),previousSourceSha:previous,scopedHold:binding,monitorTimes:times,
          timeRoutes:issuance.time37.routeCount,ordersEnabled:false,liveCertificatePublished:false,
          ordersSent:0,cancelsSent:0,positionChangesSent:0,
          files:Object.fromEntries(V4_SCOPED_PUBLICATION_KEYS.map(key=>[key,sha256(documents[key])]))};
        await newFile(join(temporary,"receipt.json"),jsonBytes(receipt),0,0o400);
        await assertMonitorCurrent();
        if ((await lease.document()).expiresAt <= Date.now()) return fail("ACCOUNT_LOCK_EXPIRED");
        const noncePath=join(dirname(TRANSACTIONS),`nonce-${issuance.lease.approvalNonceDigest}`);
        await newFile(noncePath,jsonBytes({sourceSha,approvalSourceSha,requestId,planSha256:issuance.lease.planSha256}),0,0o600);
        await syncDirectory(dirname(TRANSACTIONS));
        await syncDirectory(temporary);
        await rename(temporary,destination);
        await syncDirectory(privateRoot);
        console.log(JSON.stringify(receipt));
      } finally { await rm(temporary,{recursive:true,force:true}); }
      return;
    }
    if (publish && issuance.previousSha256) {
      const permit = runnerOrderPermitPath(sourceSha,"V12_V4");
      const activation = join(RUNNER_ORDER_PERMIT_ROOT,"bundles",`${binding.bundlePlanSha256}.active.json`);
      const paths:Record<V4ScopedPublicationKey,string> = {...V4_SHARED_EXECUTION_EVIDENCE_PATHS,
        refreshCommit:V4_REFRESH_COMMIT_PATH,refreshLease:`/var/lib/disdex/unified-deploy/refresh-leases/v4/${sourceSha}.json`,
        time37:v4TimeStopApprovalPathForSha(sourceSha),certificate:V4_PRODUCTION_CERT_PATH};
      const data:Record<V4ScopedPublicationKey,Buffer> = {routeSourceParity,v4ExecutionTests,
        establishedAsterOrders:jsonBytes(evidencePayloads.establishedAsterOrders),signedAsterAccount:jsonBytes(evidencePayloads.signedAsterAccount),
        sharedRiskAndPeers:jsonBytes(evidencePayloads.sharedRiskAndPeers),refreshCommit:jsonBytes(commit),
        refreshLease:jsonBytes(issuance.lease),time37:jsonBytes(issuance.time37),certificate:jsonBytes(certificate)};
      for (const dir of new Set(Object.values(paths).map(path => dirname(path)))) await assertRootDirectory(dir);
      const verifyGuards = async () => {
        await readV4ScopedHoldBytes(binding);
        if (!(await absent(permit)) || !(await absent(activation))) fail("ORDER_AUTHORITY_ALREADY_EXISTS");
        if (systemctl("show",monitor.unit,"--property=MainPID","--value") !== monitor.pid) fail("MONITOR_CHANGED");
        if (systemctl("list-units","--state=active,activating","--plain","--no-legend","disdex-v4-dynamic-evidence-refresh@*.service")) fail("OTHER_REFRESH_ACTIVE");
        if ((await lease.document()).expiresAt <= Date.now()) fail("ACCOUNT_LOCK_EXPIRED");
        if (Date.now() >= issuance.lease.approvalExpiresAt*1000) fail("TOKEN_EXPIRED");
      };
      await verifyGuards();
      const noncePath = join(dirname(TRANSACTIONS),`nonce-${issuance.lease.approvalNonceDigest}`);
      await assertRootDirectory(dirname(noncePath));
      await newFile(noncePath,jsonBytes({sourceSha,approvalSourceSha,requestId,planSha256:issuance.lease.planSha256}),0,0o600);
      await syncDirectory(dirname(noncePath));
      const predecessors = issuance.previousSha256;
      const metadata = new Map<string,{gid:number;mode:number}>();
      const artifacts = V4_SCOPED_PUBLICATION_KEYS.map(key => ({key,value:data[key],previousSha256:predecessors[key]}));
      await commitV4ScopedProofs(artifacts,{
        read:async key => {
          const path = paths[key as V4ScopedPublicationKey];
          try {
            const bytes = await rootFile(path,1024*1024);
            if (!metadata.has(key)) { const s = await lstat(path); metadata.set(key,{gid:s.gid,mode:s.mode&0o777}); }
            return bytes;
          } catch (error) { if (missing(error)) return null; throw error; }
        },
        replace:async (key,value) => {
          const path = paths[key as V4ScopedPublicationKey];
          if (value === null) { await unlink(path); await syncDirectory(dirname(path)); return; }
          const isReceipt = key === "time37" || key === "certificate";
          const original = sha256(value) === predecessors[key as V4ScopedPublicationKey] ? metadata.get(key) : undefined;
          const gid = original?.gid ?? (isReceipt || key === "refreshLease" ? 0 : monitor.gid);
          const mode = original?.mode ?? (isReceipt ? 0o644 : key === "refreshLease" ? 0o600 : 0o640);
          const staged = `${path}.${randomUUID()}.tmp`;
          try { await newFile(staged,value,gid,mode); await rename(staged,path); await syncDirectory(dirname(path)); }
          finally { await unlink(staged).catch(error => {if (!missing(error)) throw error;}); }
        },
        journal:async snapshots => {
          await newFile(join(packet,"publication-before.json"),jsonBytes(snapshots.map(row => ({key:row.key,
            previousBase64:row.previous?.toString("base64") ?? null,metadata:metadata.get(row.key) ?? null,nextSha256:row.nextSha256}))),0,0o600);
          await syncDirectory(packet);
        },
      },async () => {
        await verifyGuards();
        const [readCert,readTime37] = await Promise.all([readV4ProductionCertificate(sourceSha),readV4TimeStopApproval(sourceSha)]);
        if (readCert.schema !== certificate.schema || readTime37.approvedAt !== issuance.time37.approvedAt) fail("CERTIFICATE_READBACK");
      });
    }
    console.log(JSON.stringify({status:publish ? "V4_SCOPED_HOLD_CERTIFICATES_PUBLISHED" : "V4_SCOPED_HOLD_ISSUANCE_PREFLIGHT_PASS",sourceSha,approvalSourceSha,scopedHold:certificate.scopedHold,
      routes:certificate.verifiedRoutes.length,timeRoutes:issuance.time37.routeCount,readOnly:!publish,ordersEnabled:false,
      ordersSent:0,cancelsSent:0,positionChangesSent:0}));
  } finally { await lease.release(); }
}

const entry = basename(process.argv[1] ?? "");
if (entry === "disdex-v4-scoped-hold-preflight.ts" || entry === "disdex-v4-scoped-hold-preflight.cjs") main().catch(error => {
  const message = error instanceof Error ? error.message : "";
  console.error(/^V4_[A-Z0-9_]{1,110}$/.test(message) ? message : "V4_SCOPED_ROOT_PREFLIGHT_BLOCKED");
  process.exitCode = 1;
});
