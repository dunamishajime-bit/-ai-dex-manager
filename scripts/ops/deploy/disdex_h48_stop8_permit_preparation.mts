// Bundled with the exact, CI-verified HYPE runtime. Only the Root transaction
// receives these bytes through its private subprocess pipe.
import {constants} from "node:fs";
import {lstat, open} from "node:fs/promises";
import {dirname, join} from "node:path";
import {fileURLToPath} from "node:url";
import {prepareH48Stop8Certificate, prepareH48Stop8ScopedPermit} from "../../../lib/hype-h48-stop8-certificate-preparation";
import {
  H48_OWNER_PUBKEY, H48_STOP8_RECEIPT_DIR, H48_STOP8_ROOT_DIR,
  assertCurrentH48ScopedHold, checkH48Stop8RootAuthorizationEvidence,
} from "../../../lib/hype-h48-stop8-root-authority";
import {RUNNER_ORDER_PERMIT_KILL_SWITCH_PATH} from "../../../lib/runner-order-permit";

const STAGING = "/var/lib/disdex/unified-deploy/h48-stop8-certificate-staging";
const ROTATIONS = "/var/lib/disdex/unified-deploy/h48-stop8-certificate-renewals";
const APPROVALS = "/home/deploy/disdex-ui/shared/data/deploy-approvals.json";

function requireSafe(condition: unknown, reason: string): asserts condition {
  if (!condition) throw new Error(reason);
}

async function readTrusted(path: string, max: number, mutable = false) {
  const file = await open(path, constants.O_RDONLY | constants.O_NOFOLLOW | constants.O_NONBLOCK);
  try {
    const before = await file.stat();
    const trusted = mutable
      ? [0, 1000].includes(before.uid) && !(before.mode & 0o022)
      : before.uid === 0 && before.gid === 0 && !(before.mode & 0o222);
    requireSafe(before.isFile() && trusted && before.size > 0 && before.size <= max, "H48_UNTRUSTED_PERMIT_INPUT");
    const bytes = await file.readFile();
    const after = await lstat(path);
    requireSafe(before.dev === after.dev && before.ino === after.ino && before.size === after.size
      && before.mtimeMs === after.mtimeMs && before.size === bytes.length, "H48_PERMIT_INPUT_CHANGED");
    return bytes;
  } finally {
    await file.close();
  }
}

async function readToken() {
  let value = "";
  process.stdin.setEncoding("ascii");
  for await (const chunk of process.stdin) {
    value += chunk;
    requireSafe(value.length <= 16_384, "H48_PERMIT_TOKEN_TOO_LONG");
  }
  return value;
}

async function main() {
  const [sourceSha, planSha256, approvalId, runId, phase, preparationRun, ...extra] = process.argv.slice(2);
  const useStaged = phase === "use-staged-certificate";
  requireSafe(process.platform === "linux" && process.geteuid?.() === 0 && !extra.length
    && (phase === undefined || ["stage-certificate", "use-staged-certificate", "verify-rotated-certificate",
      "verify-projection-owner"].includes(phase))
    && (useStaged ? /^\d{1,20}$/.test(preparationRun) && preparationRun !== runId : preparationRun === undefined)
    && /^[a-f0-9]{40}$/.test(sourceSha) && /^[a-f0-9]{64}$/.test(planSha256)
    && /^[a-f0-9]{8}(?:-[a-f0-9]{4}){3}-[a-f0-9]{12}$/.test(approvalId) && /^\d{1,20}$/.test(runId),
    "H48_PERMIT_INVOCATION_INVALID");
  const stage = join(STAGING, runId);
  requireSafe(fileURLToPath(import.meta.url) === join(stage, "permit-preparation.mjs"), "H48_PERMIT_STAGING_INVALID");
  for (const path of [dirname(stage), stage]) {
    const meta = await lstat(path);
    requireSafe(meta.isDirectory() && meta.uid === 0 && meta.gid === 0 && !(meta.mode & 0o022),
      "H48_PERMIT_STAGING_INVALID");
  }
  const currentCertificate = phase === undefined ? undefined
    : await checkH48Stop8RootAuthorizationEvidence(sourceSha, planSha256);
  if (phase === "verify-rotated-certificate") {
    const {certificateSha256, expiresAt, killSwitchSha256} = currentCertificate!;
    process.stdout.write(JSON.stringify({certificateSha256, expiresAt, killSwitchSha256}));
    return;
  }
  const rotation = useStaged ? join(ROTATIONS, `prepare-${preparationRun}`) : undefined;
  if (rotation) {
    for (const path of [ROTATIONS, rotation]) {
      const meta = await lstat(path);
      requireSafe(meta.isDirectory() && meta.uid === 0 && meta.gid === 0 && (meta.mode & 0o777) === 0o700,
        "H48_ROTATION_STAGE_UNTRUSTED");
    }
  }
  const [planBytes, trustedOwnerPublicPem, ownerSignedToken, store, installedCertificate, installedReceipt, currentHold]
    = await Promise.all([
      readTrusted(join(stage, "plan.json"), 16_384), readTrusted(H48_OWNER_PUBKEY, 16_384), readToken(),
      readTrusted(APPROVALS, 4_000_000, true),
      readTrusted(rotation ? join(rotation, "certificate.json") : join(H48_STOP8_ROOT_DIR, sourceSha + ".json"), 16_384),
      readTrusted(rotation ? join(rotation, "receipt.json") : join(H48_STOP8_RECEIPT_DIR, sourceSha + ".json"), 16_384),
      readTrusted(RUNNER_ORDER_PERMIT_KILL_SWITCH_PATH, 65_536, true),
    ]);
  const rows: unknown = JSON.parse(store.toString("utf8"));
  requireSafe(Array.isArray(rows) && rows.length <= 10_000, "H48_PERMIT_OWNER_STORE_INVALID");
  const matches = rows.filter(row => row && typeof row === "object" && row.id === approvalId);
  requireSafe(matches.length === 1, "H48_PERMIT_OWNER_RECORD_NOT_UNIQUE");
  const input = {
    sourceSha, runId, planBytes, trustedOwnerPublicPem, ownerSignedToken, approval: matches[0],
    now: Date.now(),
  };
  if (phase === "stage-certificate") {
    const result = prepareH48Stop8Certificate(input);
    requireSafe(result.planSha256 === planSha256 && currentCertificate?.killSwitchSha256,
      "H48_ROTATION_PLAN_OR_HOLD_MISMATCH");
    await assertCurrentH48ScopedHold(currentCertificate.killSwitchSha256);
    process.stdout.write(JSON.stringify({certificateBytes: result.certificateBytes.toString("base64"),
      receiptBytes: result.receiptBytes.toString("base64")}));
    return;
  }
  const result = prepareH48Stop8ScopedPermit({...input, installedCertificate, installedReceipt, currentHold});
  requireSafe(result.planSha256 === planSha256, "H48_PERMIT_PLAN_MISMATCH");
  const hold = JSON.parse(currentHold.toString("utf8"));
  // The exact HOLD digest, validated during preparation, must still be current.
  const permit = JSON.parse(result.permitBytes.toString("utf8"));
  requireSafe(hold.active === true, "H48_PERMIT_HOLD_NOT_ACTIVE");
  await assertCurrentH48ScopedHold(permit.killSwitchSha256);
  if (phase === "verify-projection-owner") {
    process.stdout.write(JSON.stringify({sourceSha, planSha256, approvalId}));
    return;
  }
  process.stdout.write(JSON.stringify({
    permitSha256: result.permitSha256, permitBytes: result.permitBytes.toString("base64"),
  }));
}

main().catch((error: unknown) => {
  const reason = error instanceof Error ? error.message : "";
  console.error(/^H48_[A-Z0-9_:]{4,113}$/.test(reason) ? reason : "H48_SIGNED_PERMIT_PREPARATION_FAILED");
  process.exitCode = 1;
});
