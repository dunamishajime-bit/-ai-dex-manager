import { constants } from "node:fs";
import { lstat, mkdir, open } from "node:fs/promises";
import { dirname, join } from "node:path";
import { fileURLToPath } from "node:url";
import { installH48CertificateOnly } from "../lib/hype-h48-stop8-certificate-installation";
import { prepareH48Stop8Certificate, prepareH48Stop8ScopedPermit } from "../lib/hype-h48-stop8-certificate-preparation";
import { validateH48CertificatePlan } from "../lib/hype-h48-stop8-certificate-plan";
import { assertCurrentH48ScopedHold, H48_OWNER_PUBKEY, H48_STOP8_ROOT_DIR,
  H48_STOP8_RECEIPT_DIR } from "../lib/hype-h48-stop8-root-authority";
import { RUNNER_ORDER_PERMIT_KILL_SWITCH_PATH } from "../lib/runner-order-permit";

const RELEASES = "/home/deploy/disdex-trading/releases";
const STAGING = "/var/lib/disdex/unified-deploy/h48-stop8-certificate-staging";
const APPROVALS = "/home/deploy/disdex-ui/shared/data/deploy-approvals.json";
const SHA = /^[0-9a-f]{40}$/;
const DIGEST = /^[0-9a-f]{64}$/;
const UUID = /^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$/;
const fail = (reason:string): never => { throw new Error("H48_STOP8_ISSUER_" + reason); };

async function rootDirectory(path:string, create = false) {
  if (create) {
    try { await mkdir(path,{mode:0o755}); }
    catch (error) { if ((error as NodeJS.ErrnoException).code !== "EEXIST") throw error; }
  }
  const info = await lstat(path);
  if (!info.isDirectory() || info.uid !== 0 || info.gid !== 0 || (info.mode & 0o022))
    fail("UNTRUSTED_DIRECTORY");
}
async function readTrusted(path:string, limit:number, mutableOwnerStore = false) {
  const handle = await open(path,constants.O_RDONLY|constants.O_NOFOLLOW|constants.O_NONBLOCK);
  try {
    const before = await handle.stat();
    const allowedMetadata = mutableOwnerStore
      ? [0,1000].includes(before.uid) && (before.mode & 0o022) === 0
      : before.uid === 0 && before.gid === 0 && (before.mode & 0o222) === 0;
    if (!before.isFile() || !allowedMetadata || before.size <= 0 || before.size > limit)
      fail("UNTRUSTED_INPUT");
    const bytes = await handle.readFile();
    const after = await lstat(path);
    if (after.dev !== before.dev || after.ino !== before.ino || after.size !== before.size ||
        bytes.length !== before.size || after.mtimeMs !== before.mtimeMs)
      fail("INPUT_CHANGED");
    return bytes;
  } finally { await handle.close(); }
}
async function readToken() {
  let token = "";
  process.stdin.setEncoding("ascii");
  for await (const part of process.stdin) {
    token += part;
    if (token.length > 16_385) fail("TOKEN_SIZE");
  }
  return token.trim();
}

async function main() {
  const [mode,sourceSha,planSha256,approvalId,runId,...extra] = process.argv.slice(2);
  if (process.platform !== "linux" || process.geteuid?.() !== 0) fail("ROOT_REQUIRED");
  if (extra.length || !["--preflight","--publish","--permit-preflight"].includes(mode) || !SHA.test(sourceSha) ||
      !DIGEST.test(planSha256) || !UUID.test(approvalId) || !/^\d{1,20}$/.test(runId))
    fail("INVALID_INVOCATION");
  const release = join(RELEASES,sourceSha);
  if (dirname(dirname(fileURLToPath(import.meta.url))) !== release) fail("IMMUTABLE_RELEASE_REQUIRED");
  await rootDirectory(release);
  if ((await readTrusted(join(release,".disdex-release-sha"),128)).toString("ascii").trim() !== sourceSha)
    fail("RELEASE_MARKER_MISMATCH");
  const stage = join(STAGING,runId);
  await rootDirectory(STAGING);
  await rootDirectory(stage);
  const [planBytes, trustedOwnerPublicPem, ownerSignedToken] = await Promise.all([
    readTrusted(join(stage,"plan.json"),16_384),readTrusted(H48_OWNER_PUBKEY,16_384),readToken(),
  ]);
  const {plan,planSha256:verifiedPlan} = validateH48CertificatePlan(planBytes,sourceSha);
  if (verifiedPlan !== planSha256 || !plan.killSwitchSha256) fail("EXACT_PROTECTED_PLAN_REQUIRED");
  await assertCurrentH48ScopedHold(plan.killSwitchSha256!);

  // The bridge record is read from the production store, never from stdin or
  // from the staged delivery. Preparation also verifies the Ed25519 token.
  const rows:unknown = JSON.parse((await readTrusted(APPROVALS,4_000_000,true)).toString("utf8"));
  if (!Array.isArray(rows) || rows.length > 10_000) fail("APPROVAL_STORE_INVALID");
  const matches = (rows as unknown[]).filter(row =>
    row && typeof row === "object" && "id" in row && row.id === approvalId);
  if (matches.length !== 1) fail("APPROVAL_NOT_UNIQUE");
  const input = {sourceSha,runId,planBytes,trustedOwnerPublicPem,ownerSignedToken,now:Date.now(),
    approval:matches[0] as Parameters<typeof prepareH48Stop8Certificate>[0]["approval"]};
  if(mode==="--permit-preflight"){
    const [installedCertificate,installedReceipt,currentHold]=await Promise.all([
      readTrusted(join(H48_STOP8_ROOT_DIR,sourceSha+".json"),16_384),
      readTrusted(join(H48_STOP8_RECEIPT_DIR,sourceSha+".json"),16_384),
      readTrusted(RUNNER_ORDER_PERMIT_KILL_SWITCH_PATH,65_536,true),
    ]);
    const result=prepareH48Stop8ScopedPermit({...input,now:Date.now(),installedCertificate,installedReceipt,currentHold});
    console.log(JSON.stringify({status:"H48_STOP8_PERMIT_PREPARATION_ONLY",sourceSha,planSha256,
      permitSha256:result.permitSha256,expiresAt:result.expiresAt,ordersEnabled:false,orderPermitIssued:false}));
    return;
  }
  const prepared = prepareH48Stop8Certificate(input);
  if (mode === "--preflight") {
    console.log(JSON.stringify({status:"H48_STOP8_CERTIFICATE_PREFLIGHT_ONLY",sourceSha,planSha256,
      certificateSha256:prepared.certificateSha256,ordersEnabled:false,orderPermitIssued:false}));
    return;
  }
  await rootDirectory(dirname(H48_STOP8_ROOT_DIR),true);
  await rootDirectory(H48_STOP8_ROOT_DIR,true);
  await rootDirectory(H48_STOP8_RECEIPT_DIR,true);
  await assertCurrentH48ScopedHold(plan.killSwitchSha256!);
  const result = await installH48CertificateOnly(input,{
    plan:join(H48_STOP8_ROOT_DIR,sourceSha+".plan.json"),
    certificate:join(H48_STOP8_ROOT_DIR,sourceSha+".json"),
    receipt:join(H48_STOP8_RECEIPT_DIR,sourceSha+".json"),
    permit:join(H48_STOP8_ROOT_DIR,sourceSha+".order-enable.json"),
    lock:join(H48_STOP8_RECEIPT_DIR,sourceSha+".issue-lock"),
  });
  await assertCurrentH48ScopedHold(plan.killSwitchSha256!);
  console.log(JSON.stringify(result));
}

main().catch(error=>{
  const reason = error instanceof Error ? error.message : "";
  console.error(/^(?:H48_STOP8_ISSUER_|H48_STOP8_ROOT_GRANT_INVALID:|H48_CERT_(?:PREPARE|INSTALL):)[A-Z0-9_]+$/.test(reason)
    ? reason : "H48_STOP8_ISSUER_FAIL_CLOSED");
  process.exitCode = 1;
});
