/** Protected Root readback for an exact V4 scoped HOLD issuance request. */
import {createHash} from "node:crypto";
import {constants} from "node:fs";
import {lstat,open,realpath} from "node:fs/promises";
import {join,resolve} from "node:path";
import {pathToFileURL} from "node:url";
import {AsterV3Client} from "../../../lib/aster-v3-client";
import {FileAccountOrderLock} from "../../../lib/disdex-account-order-lock";
import {prepareV4ScopedHoldIssuance} from "../../../lib/v12-v4-scoped-hold-issuance";
import {readV4ScopedHoldBytes,validateV4ScopedHoldBinding} from "../../../lib/v12-v4-scoped-hold-evidence";
import {createV4EvidenceFetch} from "../../../lib/v12-v4-monitor-only";

const TRANSACTIONS = "/var/lib/disdex/unified-deploy/v4-scoped-hold/transactions";
const OWNER_KEY = "/var/lib/disdex/unified-deploy/owner-approval-public.pem";
const RUNTIME_DIR = "/var/lib/disdex/shared";
const RUNTIME_PATHS = {DISDEX_V4_DYNAMIC_SHARED_RISK_PATH:join(RUNTIME_DIR,"crypto-daily-risk.json"),
  DISDEX_V4_DYNAMIC_MARGIN_PATH:join(RUNTIME_DIR,"margin-risk/guard-live.json"),
  DISDEX_V4_DYNAMIC_PENDING_PATH:join(RUNTIME_DIR,"pending-exposure.json")};
const RUNNERS = ["FET_BRK48_RESIDUAL","IDLE_PRIORITY_SHORT","PENGU_V8","QUALITY102_CAUSAL_V1","V12_V4","V52"];
const sha256 = (bytes: Buffer | string) => createHash("sha256").update(bytes).digest("hex");
const fail = (reason: string): never => { throw Error(`V4_SCOPED_ROOT_PREFLIGHT_${reason}`); };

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
  if (process.getuid?.() !== 0 || process.argv.length !== 5) fail("ROOT_AND_EXACT_ARGS_REQUIRED");
  const [sourceSha,approvalSourceSha,requestId] = process.argv.slice(2);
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
  const issuance = prepareV4ScopedHoldIssuance({planBytes,sourceSha,approvalSourceSha,now:Date.now(),ownerSignedToken:token.toString("ascii").trim(),
    trustedOwnerPublicPem:publicPem,holdBytes,staticEvidence:{routeSourceParity,v4ExecutionTests},bundleBinding:binding,
    collectorSha256:sha256(collectorBytes)});
  // The existing immutable overlay producer owns the API budget, signed GET and
  // runtime reconciliations. Confirm its bytes against the plan packet before import.
  if (await realpath(collector) !== collector) fail("COLLECTOR_PATH");
  const refresh = await import(pathToFileURL(collector).href);
  refresh.validateV4RefreshLease({lease:issuance.lease,sha:sourceSha});
  for (const [name,path] of Object.entries(RUNTIME_PATHS)) {
    if (process.env[name] && process.env[name] !== path) fail("SHARED_RUNTIME_PATH");
  }
  refresh.assertV4RefreshRateBudget(process.env.DISDEX_ASTER_GLOBAL_RATE_BUDGET_PATH,process.env.DISDEX_ASTER_RATE_BUDGET_PROXY_SOCKET,sourceSha);
  const client = new AsterV3Client({baseUrl:process.env.ASTER_FUTURES_BASE_URL,userAddress:process.env.ASTER_USER_ADDRESS,
    privateKey:process.env.ASTER_API_PRIVATE_KEY as `0x${string}` | undefined,requestTimeoutMs:10000,
    readOnlyRateLimitMaxRetries:0,fetchImpl:createV4EvidenceFetch(fetch)});
  const lock = new FileAccountOrderLock(join(RUNTIME_DIR,"account-order.lock"),120000,join(RUNTIME_DIR,"pending-exposure.json"));
  const lease = await lock.acquire("V4_SCOPED_CERTIFICATE_PREFLIGHT","ASTER_FUTURES");
  if (!lease) return fail("ACCOUNT_LOCK_BUSY");
  try {
    const now = Date.now();
    const evidencePayloads = await refresh.collectV4DynamicEvidence({sha:sourceSha,client,now,
      runtime:await refresh.readRuntimeSnapshot(binding),scopedHold:binding});
    const evidenceSha256 = Object.fromEntries(Object.entries(evidencePayloads).map(([key,value]) =>
      [key,sha256(JSON.stringify(value,null,2)+"\n")]));
    refresh.assertHealthyV4DynamicRuntime(await refresh.readRuntimeSnapshot(binding),Date.now(),binding);
    const {capturedAt,refreshGeneration} = evidencePayloads.signedAsterAccount;
    const certificate = issuance.buildCertificate({schema:"disdex-v4-dynamic-evidence-commit/v1",sha:sourceSha,
      scope:issuance.lease.scope,authorizesTrading:false,ordersEnabled:false,capturedAt,refreshGeneration,
      leaseId:issuance.lease.leaseId,planSha256:issuance.lease.planSha256,leaseApprovedAt:issuance.lease.approvedAt,
      leaseExpiresAt:issuance.lease.expiresAt,evidenceSha256,evidencePayloads},await readV4ScopedHoldBytes(binding),Date.now());
    console.log(JSON.stringify({status:"V4_SCOPED_HOLD_ISSUANCE_PREFLIGHT_PASS",sourceSha,approvalSourceSha,scopedHold:certificate.scopedHold,
      routes:certificate.verifiedRoutes.length,timeRoutes:issuance.time37.routeCount,readOnly:true,ordersEnabled:false,
      ordersSent:0,cancelsSent:0,positionChangesSent:0}));
  } finally { await lease.release(); }
}

if (process.argv[1]?.endsWith("disdex-v4-scoped-hold-preflight.ts")) main().catch(error => {
  const message = error instanceof Error ? error.message : "";
  console.error(/^V4_[A-Z0-9_]{1,110}$/.test(message) ? message : "V4_SCOPED_ROOT_PREFLIGHT_BLOCKED");
  process.exitCode = 1;
});
