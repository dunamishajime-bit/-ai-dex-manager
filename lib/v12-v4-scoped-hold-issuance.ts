import {createHash,createPublicKey,verify} from "node:crypto";
import validity from "../config/v12-v4-evidence-validity.json";
import {canonicalJson,DEPLOY_APPROVAL_OPERATOR_TARGET,DEPLOY_APPROVAL_REPOSITORY,DEPLOY_APPROVAL_ROUTE,
  DEPLOY_APPROVAL_SCHEMA,DEPLOY_APPROVAL_TARGET} from "./deploy-approval-token";
import {validateV4ProductionCertificate,validateV4SharedExecutionEvidencePayloads,
  type V4ScopedHoldCertificate} from "./v12-v4-certified-gates";
import {PRODUCTION_EXIT_CATALOG} from "./v12-v4-production-lifecycle";
import {V12_V4_CERTIFIED_GROSS_CONTRACT} from "./v12-v4-production-contract";
import {validateV4RefreshCommit} from "./v12-v4-refresh-commit";
import {assertV4ScopedHoldBytes,validateV4ScopedHoldBinding,type V4ScopedHoldBinding} from "./v12-v4-scoped-hold-evidence";
import {V12_V4_TIME_EMERGENCY_RESEARCH_ID} from "./v12-v4-time-emergency-stop-research";
import {validateV4TimeApproval} from "./v12-v4-time-stop-approval";
import {V12_V4_V2_POLICY} from "./v12-v4-v2-shadow";
import {validateV4PublicationPredecessors} from "./v12-v4-scoped-hold-publication";

const PRODUCTION_ACK = "I_AUTHORIZE_CERTIFIED_V12_V4_WITH_STABLE4_SCOPED_HOLD";
const TIME37_ACK = "I_APPROVE_V12_V4_TIME37_FIXED8_EMERGENCY_STOP";
const RISKS = {v4FirstLiveFillNotYetObserved:true,weakIndependentForwardPerformance:true} as const;
const STATIC_KEYS = ["routeSourceParity","v4ExecutionTests"] as const;
type StaticEvidence = Record<(typeof STATIC_KEYS)[number],Buffer>;
const digest = (bytes: Uint8Array | string) => createHash("sha256").update(bytes).digest("hex");
const fail = (reason: string): never => { throw Error(`V4_SCOPED_ISSUANCE_${reason}`); };

function exactRecord(value: unknown, keys: readonly string[], reason: string): Record<string,unknown> {
  if (!value || typeof value !== "object" || Array.isArray(value)
      || Object.keys(value).length !== keys.length || !keys.every(key => Object.hasOwn(value,key))) fail(reason);
  return value as Record<string,unknown>;
}

function parseJson(bytes: Buffer, reason: string): unknown {
  if (bytes.length === 0 || bytes.length > 1024 * 1024) fail(reason);
  try { return JSON.parse(bytes.toString("utf8")); } catch { return fail(reason); }
}

function decodeBase64(value: unknown): Buffer {
  if (typeof value !== "string" || value.length === 0 || value.length > 16384) return fail("TOKEN_ENCODING");
  const raw = Buffer.from(value,"base64");
  if (raw.toString("base64") !== value) fail("TOKEN_ENCODING");
  return raw;
}

function verifyPreparationToken(input: {
  ownerSignedToken: string; trustedOwnerPublicPem: string | Buffer; sourceSha: string; planSha256: string; now: number;
  scope: "V12_V4" | "STABLE4_SCOPED_RUNNERS";
}) {
  const raw = decodeBase64(input.ownerSignedToken);
  const token = exactRecord(parseJson(raw,"TOKEN_FORMAT"),["payload","signature"],"TOKEN_FORMAT");
  if (canonicalJson(token) !== raw.toString("utf8")) fail("TOKEN_NONCANONICAL");
  const p = exactRecord(token.payload,["schema","repository","deploymentTarget","operatorTarget","route",
    "sourceSha","scope","operator","nonce","issuedAt","expiresAt","planSha256","ordersEnabled"],"TOKEN_PAYLOAD");
  const {nonce,issuedAt,expiresAt} = p;
  if (p.schema !== DEPLOY_APPROVAL_SCHEMA || p.repository !== DEPLOY_APPROVAL_REPOSITORY
      || p.deploymentTarget !== DEPLOY_APPROVAL_TARGET || p.operatorTarget !== DEPLOY_APPROVAL_OPERATOR_TARGET
      || p.route !== DEPLOY_APPROVAL_ROUTE || p.scope !== input.scope || p.operator !== "dunamishajime-bit"
      || p.sourceSha !== input.sourceSha || p.planSha256 !== input.planSha256 || p.ordersEnabled !== false
      || typeof nonce !== "string" || !/^[a-f0-9]{32}$/.test(nonce)
      || typeof issuedAt !== "number" || typeof expiresAt !== "number"
      || !Number.isSafeInteger(issuedAt) || issuedAt <= 0 || !Number.isSafeInteger(expiresAt)
      || expiresAt <= issuedAt || expiresAt - issuedAt > 300
      || issuedAt * 1000 > input.now || expiresAt * 1000 <= input.now) return fail("TOKEN_IDENTITY_OR_TIME");
  const signature = decodeBase64(token.signature);
  const pubkey = createPublicKey(input.trustedOwnerPublicPem);
  if (signature.length !== 64 || pubkey.asymmetricKeyType !== "ed25519"
      || !verify(null,Buffer.from(canonicalJson(p)),pubkey,signature)) fail("TOKEN_SIGNATURE");
  return {nonce,issuedAt,expiresAt};
}

/** Prepare artifacts in memory; the protected caller supplies verified Root plan,
 * immutable static files and the separately read current HOLD/bundle identity. */
export function prepareV4ScopedHoldIssuance(input: {
  planBytes: Buffer; sourceSha: string; approvalSourceSha: string; now: number; ownerSignedToken: string;
  trustedOwnerPublicPem: string | Buffer; holdBytes: Buffer; staticEvidence: StaticEvidence;
  bundleBinding: V4ScopedHoldBinding; collectorSha256: string;
}) {
  const {sourceSha,approvalSourceSha,now} = input;
  if (![sourceSha,approvalSourceSha].every(sha => /^[a-f0-9]{40}$/.test(sha))
      || !Number.isSafeInteger(now) || now <= 0) fail("CANDIDATE");
  const planSha256 = digest(input.planBytes);
  // The exact workflow candidate may contain a plan for an already frozen
  // service release. Signing that candidate avoids a self-referencing SHA.
  const rawPlan = parseJson(input.planBytes,"PLAN") as Record<string,unknown> | null;
  const v4Only = rawPlan?.schema === "disdex-v4-scoped-hold-issuance-plan/v3";
  const publish = v4Only || rawPlan?.schema === "disdex-v4-scoped-hold-issuance-plan/v2";
  const scope = v4Only ? "V12_V4" : "STABLE4_SCOPED_RUNNERS";
  const token = verifyPreparationToken({...input,sourceSha:approvalSourceSha,planSha256,scope});
  const fields = ["schema","sourceSha","ordersEnabled","scopedHold","time37Policy","time37Acknowledgement",
    "productionAcknowledgement","risksAcknowledged","staticEvidenceSha256","collectorSha256"];
  if (publish) fields.push("previousSha256");
  const plan = exactRecord(rawPlan,fields,"PLAN");
  if ((!publish && plan.schema !== "disdex-v4-scoped-hold-issuance-plan/v1") || plan.sourceSha !== sourceSha || plan.ordersEnabled !== false
      || plan.time37Policy !== V12_V4_TIME_EMERGENCY_RESEARCH_ID || plan.time37Acknowledgement !== TIME37_ACK
      || plan.productionAcknowledgement !== PRODUCTION_ACK || canonicalJson(plan.risksAcknowledged) !== canonicalJson(RISKS)) fail("POLICY");
  if (!/^[a-f0-9]{64}$/.test(input.collectorSha256) || plan.collectorSha256 !== input.collectorSha256) fail("COLLECTOR_DIGEST");
  const scopedHold = validateV4ScopedHoldBinding(plan.scopedHold);
  if (canonicalJson(scopedHold) !== canonicalJson(validateV4ScopedHoldBinding(input.bundleBinding))) fail("BUNDLE_BINDING");
  assertV4ScopedHoldBytes(input.holdBytes,scopedHold);
  const staticHashes = exactRecord(plan.staticEvidenceSha256,STATIC_KEYS,"STATIC_HASHES");
  const routeHash = digest(input.staticEvidence.routeSourceParity);
  const testsHash = digest(input.staticEvidence.v4ExecutionTests);
  if (routeHash !== staticHashes.routeSourceParity || testsHash !== staticHashes.v4ExecutionTests) fail("STATIC_DIGEST");
  const staticPayloads = {
    routeSourceParity:parseJson(input.staticEvidence.routeSourceParity,"STATIC_ROUTE"),
    v4ExecutionTests:parseJson(input.staticEvidence.v4ExecutionTests,"STATIC_TESTS"),
  };
  const approvedAt = Math.floor(now / 1000);
  const approvalNonceDigest = digest(token.nonce);
  const lease = Object.freeze({schema:"disdex-v4-evidence-refresh-lease/v2",repository:DEPLOY_APPROVAL_REPOSITORY,
    deploymentTarget:DEPLOY_APPROVAL_TARGET,operatorTarget:DEPLOY_APPROVAL_OPERATOR_TARGET,scope:"V4_EVIDENCE_REFRESH_ONLY",
    route:DEPLOY_APPROVAL_ROUTE,approvedSha:sourceSha,approvedRunner:"V12_V4",approvedRunners:["V12_V4"],
    approvedShaByRunner:{V12_V4:sourceSha},releaseRoot:`/home/deploy/disdex-trading/releases/${sourceSha}`,
    evidenceRoot:"/etc/disdex/v12-v4-evidence",outputPath:"/var/lib/disdex/unified-deploy/v4-evidence/evidence-refresh-last.json",
    planSha256,ordersEnabled:false,signatureVerified:true,authorizationMethod:"OWNER_SIGNED_TOKEN",approvalNonceDigest,
    approvalIssuedAt:token.issuedAt,approvalExpiresAt:token.expiresAt,approvedAt,
    expiresAt:approvedAt + 86400,leaseId:approvalNonceDigest.slice(0,32),scopedHold,
  });
  const time37 = validateV4TimeApproval({schema:"disdex-v12-v4-time-stop-approval/v1",approvedSha:sourceSha,
    approvedAt:new Date(now).toISOString(),routeCount:37,policyId:V12_V4_TIME_EMERGENCY_RESEARCH_ID,
    operatorAcknowledgement:TIME37_ACK},sourceSha,now);

  /** Called with the signed-GET refresh commit generated under this lease. */
  function buildCertificate(rawCommit: unknown, currentHold: Buffer, verifiedAt: number): V4ScopedHoldCertificate {
    if (!Number.isSafeInteger(verifiedAt) || verifiedAt < now || verifiedAt >= token.expiresAt * 1000) fail("TOKEN_EXECUTION_EXPIRED");
    assertV4ScopedHoldBytes(currentHold,scopedHold);
    const hashes = validateV4RefreshCommit(rawCommit,sourceSha,verifiedAt);
    const commit = rawCommit as {planSha256:string;leaseId:string;leaseApprovedAt:number;leaseExpiresAt:number;
      capturedAt:string;refreshGeneration:string;evidencePayloads:Record<"establishedAsterOrders"|"signedAsterAccount"|"sharedRiskAndPeers",Record<string,unknown>>};
    if (commit.planSha256 !== planSha256 || commit.leaseId !== lease.leaseId
        || commit.leaseApprovedAt !== lease.approvedAt || commit.leaseExpiresAt !== lease.expiresAt
        || Object.values(commit.evidencePayloads).some(p => p.capturedAt !== commit.capturedAt
          || p.refreshGeneration !== commit.refreshGeneration)) fail("REFRESH_LEASE_BINDING");
    for (const venue of [commit.evidencePayloads.signedAsterAccount,commit.evidencePayloads.establishedAsterOrders]) {
      if (venue.signedGet !== true || !Array.isArray(venue.openOrders) || venue.openOrders.length !== 0
          || !Array.isArray(venue.positions) || !venue.positions.every(row => row && typeof row.positionAmt === "string"
            && /^-?0+(?:\.0+)?$/.test(row.positionAmt))) fail("VENUE_NOT_FLAT");
    }
    validateV4SharedExecutionEvidencePayloads({...staticPayloads,...commit.evidencePayloads},sourceSha,verifiedAt,true,scopedHold);
    const certificate: V4ScopedHoldCertificate = {schema:"disdex-v12-v4-production-certification/v5",
      approvedSha:sourceSha,policyId:V12_V4_V2_POLICY,approvedAt:new Date(verifiedAt).toISOString(),
      validUntil:new Date(verifiedAt+validity.certificateDays*86400000).toISOString(),
      verifiedRoutes:PRODUCTION_EXIT_CATALOG.map(route => route.route),venueEvidenceBasis:"ESTABLISHED_ASTER_PRODUCTION_EXECUTION",
      evidenceSha256:{routeSourceParity:routeHash,v4ExecutionTests:testsHash,
        establishedAsterOrders:hashes.establishedAsterOrders,signedAsterAccount:hashes.signedAsterAccount,
        sharedRiskAndPeers:hashes.sharedRiskAndPeers},approvedGross:V12_V4_CERTIFIED_GROSS_CONTRACT,
      risksAcknowledged:RISKS,operatorAcknowledgement:PRODUCTION_ACK,dynamicRefreshPolicy:"BOUNDED_ROOT_SCOPED_HOLD_REFRESH_V1",
      scopedHold};
    validateV4ProductionCertificate(certificate,sourceSha,verifiedAt);
    return certificate;
  }

  const previousSha256 = publish ? validateV4PublicationPredecessors(plan.previousSha256) : undefined;
  return {lease,time37,buildCertificate,previousSha256,ordersEnabled:false as const};
}
