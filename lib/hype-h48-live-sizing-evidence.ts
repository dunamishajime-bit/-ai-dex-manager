import {constants} from "node:fs";
import {open} from "node:fs/promises";
import {isDeepStrictEqual} from "node:util";
import type {AccountLockHandle} from "./disdex-account-order-lock";
import {normalizePendingExposureRegistry} from "./disdex-pending-exposure-registry";
import {readSharedKillSwitch} from "./disdex-shared-kill-switch";
import type {DirectTradeExecutor} from "./direct-trade-executor";
import type {PortfolioDdGovernorState} from "./disdex-portfolio-dd-governor";
import type {H48AllRunnerRiskObservation} from "./hype-h48-allrunner-risk-precheck";
import type {H48SizingContext,H48SizingDdReceipt,H48SizingDdVerifier} from "./hype-h48-entry-sizing-dd-candidate";
import type {H48SignedVenueSnapshot} from "./hype-h48-execution-journal";
import {checkH48Stop8RootAuthorizationEvidence} from "./hype-h48-stop8-root-authority";
import {RUNNER_ORDER_PERMIT_KILL_SWITCH_PATH} from "./runner-order-permit";
import {readCurrentStable4DdAdmission} from "./stable4-live-preorder-dd";

const SHARED="/var/lib/disdex/shared/";
const TARGET_GROSS=1.50;

async function readRiskFile(path:string):Promise<unknown>{
  const handle=await open(SHARED+path,constants.O_RDONLY|constants.O_NOFOLLOW|constants.O_NONBLOCK);
  try {
    const info=await handle.stat();
    if(!info.isFile()||info.size<1||info.size>2_000_000||(info.mode&0o002)!==0)
      throw Error("H48_SHARED_RISK_FILE_UNSAFE");
    return JSON.parse(await handle.readFile("utf8"));
  } finally {await handle.close();}
}

export function h48FuturesUsdtEquity(venue:H48SignedVenueSnapshot){
  const wallet=venue.usdtWallet;
  if(venue.source!=="ASTER_SIGNED_READ_ONLY"||wallet?.asset!=="USDT"||
     !Number.isFinite(wallet.balance)||wallet.balance<=0||
     !venue.positions.every(p=>Number.isFinite(p.unrealizedPnl)&&p.symbol.endsWith("USDT")))
    throw Error("H48_FUTURES_USDT_DENOMINATOR_INVALID");
  const equity=wallet.balance+venue.positions.reduce((p,row)=>p+row.unrealizedPnl,0);
  if(!Number.isFinite(equity)||equity<=0) throw Error("H48_FUTURES_USDT_DENOMINATOR_INVALID");
  return equity;
}

export async function readH48LiveRiskObservation(venue:H48SignedVenueSnapshot,
  requestedHypeNotionalUsd:number):Promise<H48AllRunnerRiskObservation>{
  const [pending,sharedDailyRisk,ddState,marginGuard,killSwitch]=await Promise.all([
    readRiskFile("pending-exposure.json"),readRiskFile("crypto-daily-risk.json"),
    readRiskFile("portfolio-dd-governor.json"),readRiskFile("margin-risk/guard-live.json"),
    readSharedKillSwitch({NODE_ENV:"production",DISDEX_SHARED_KILL_SWITCH_FILE:RUNNER_ORDER_PERMIT_KILL_SWITCH_PATH}),
  ]);
  return {
    now:Date.now(),accountEquityUsd:h48FuturesUsdtEquity(venue),venue,
    pending:normalizePendingExposureRegistry(pending),sharedDailyRisk,ddState:ddState as PortfolioDdGovernorState,
    marginGuard:marginGuard as H48AllRunnerRiskObservation["marginGuard"],killSwitch,requestedHypeNotionalUsd,
  };
}

/** In-process issuance under the authenticated account lease. A receipt
 * copied from a file or carried across leases cannot pass the verifier. */
export class H48LiveSizingEvidence implements H48SizingDdVerifier {
  private issued?:{receipt:H48SizingDdReceipt;entry:H48SizingContext["entry"]};
  constructor(private readonly dependencies:{
    sourceSha:string;planSha256:string;lease:AccountLockHandle;
    normalizer:Pick<DirectTradeExecutor,"normalizeMarketQuantity">;
  }){}

  private async assertLease(){
    const lease=this.dependencies.lease;
    const document=await lease.document();
    const now=Date.now();
    if(document.accountScope!=="ASTER_FUTURES"||document.leaseId!==lease.leaseId||
       document.ownerId!==lease.ownerId||document.acquiredAt>now||document.expiresAt<=now)
      throw Error("H48_SIZING_ACCOUNT_LEASE_INVALID");
  }

  async readEntryEvidence(context:H48SizingContext):Promise<H48SizingDdReceipt>{
    this.issued=undefined;
    const {sourceSha,planSha256,entry,venue}=context;
    if(sourceSha!==this.dependencies.sourceSha||planSha256!==this.dependencies.planSha256||
       !venue?.usdtWallet||!Number.isFinite(entry.open)||entry.open<=0)
      throw Error("H48_SIZING_CONTEXT_INVALID");
    await this.assertLease();
    const approval=await checkH48Stop8RootAuthorizationEvidence(sourceSha,planSha256);
    if(!approval.killSwitchSha256) throw Error("H48_SCOPED_APPROVAL_REQUIRED");
    const dd=await readCurrentStable4DdAdmission({runner:"HYPE",runtimeSha:sourceSha});
    const equity=h48FuturesUsdtEquity(venue);
    if(Math.abs(dd.state.accountEquityUsd-equity)>Math.max(1e-9,equity*1e-10))
      throw Error("H48_CURRENT_ACCOUNT_MARK_UNRECONCILED");
    const normalized=await this.dependencies.normalizer.normalizeMarketQuantity(
      "HYPEUSDT",TARGET_GROSS*equity/entry.open,entry.open,
    );
    const risk=await readH48LiveRiskObservation(venue,normalized.notional);
    await this.assertLease();
    const now=Date.now();
    const receipt:H48SizingDdReceipt={
      schema:"H48_SIZING_DD_CANDIDATE_V1",scope:"HYPE_TREND_LONG",accountScope:"ASTER_FUTURES",
      sourceSha,planSha256,entryTs:entry.openTs,issuedAt:now,expiresAt:Math.min(now+30_000,approval.expiresAt),
      proofId:dd.state.proofId,policyDigest:planSha256,dd:dd.state,ddBaselineAt:dd.baselineAt,
      targetGross:TARGET_GROSS,equityUsd:equity,walletBalanceUsd:venue.usdtWallet.balance,
      referencePrice:entry.open,accountObservedAt:venue.usdtWallet.observedAt,normalized,risk,
    };
    this.issued={receipt:structuredClone(receipt),entry:structuredClone(entry)};
    return receipt;
  }

  async assertVerified(receipt:H48SizingDdReceipt,context:H48SizingContext){
    const issued=this.issued;
    this.issued=undefined;
    if(!issued||!isDeepStrictEqual(issued.receipt,receipt)||!isDeepStrictEqual(issued.entry,context.entry)||
       !isDeepStrictEqual(issued.receipt.risk.venue,context.venue)||receipt.sourceSha!==context.sourceSha||
       receipt.planSha256!==context.planSha256||receipt.expiresAt<=Date.now()) throw Error("H48_SIZING_RECEIPT_UNVERIFIED");
    await this.assertLease();
  }
}
