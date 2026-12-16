import {open,readFile,writeFile,rename,mkdir,stat} from "node:fs/promises";
import {constants} from "node:fs";
import {dirname,join} from "node:path";
import {randomUUID,createHash} from "node:crypto";
import {Stable4CumulativeDdLedger,type Stable4CumulativeDdSnapshot} from "./stable4-cumulative-dd-ledger";
import {RUNNER_DD_IDS,type RunnerDdObservation} from "./disdex-runner-cumulative-dd";
import {reconcileStable4LiveMark,exactVenueId,verifiedOperatorOrders,type LiveDdBaseline,type LiveOwnedOrder} from "./stable4-live-accounting";
import {attestStable4ExternalOrder,verifyStable4ExternalOrderFills,type Stable4ExternalOrder} from "./stable4-live-external-order";
import {readStable4DdWallet} from "./stable4-live-dd-baseline";
import type {Stable4LiveIntent} from "./stable4-live-preorder-dd";
import {verifyStable4ManualClose,type Stable4ManualCloseProof} from "./stable4-live-manual-close";
import type { Stable4OperatorRoundTrip } from "./stable4-live-manual-roundtrip";
type Row=Record<string,unknown>;
export interface Stable4ReadOnlyAccountClient{
 getBalances():Promise<unknown>;getPositions():Promise<unknown>;
 getOrder(symbol:string,id:string):Promise<unknown>;
 getOrderByVenueId?(symbol:string,id:string):Promise<unknown>;
 getOpenOrders?():Promise<unknown>;
 getUserTrades(symbol:string,input:{startTime?:number;endTime?:number;fromId?:string;limit:number}):Promise<unknown>;
 getIncomeHistory(input:{startTime:number;endTime:number;limit:number}):Promise<unknown>;
}
type ExternalReconciliationCheckpoint={since:number;intentBytes:number;intentSha256:string;settledKeys:string[]};
type Book={schema:"stable4-live-private-book/v1";baselineAt:number;orders:Record<string,LiveOwnedOrder>;fills:Record<string,Row>;income:Record<string,Row>;incomeFetchedUntil:number;tradeCursors:Record<string,string>;tradeScannedThrough?:Record<string,number>;committedExternalFlow:number;committedOperatorPnlUsd?:number;committedLedger?:Stable4CumulativeDdSnapshot & {liveEvidence?:Record<string,unknown>};backfillFrom?:number;externalReconciliation?:ExternalReconciliationCheckpoint;externalOrders?:Record<string,Stable4ExternalOrder>};
const intentDigest=(bytes:Buffer)=>createHash("sha256").update(bytes).digest("hex");
const TRADE_PAGE_SIZE = 1000;
const MAX_TRADE_WINDOW_MS = 7 * 24 * 60 * 60 * 1000;
const TRADE_SCAN_OVERLAP_MS = 5 * 60 * 1000;
function rows(x:unknown):Row[]{if(!Array.isArray(x)||x.some(r=>!r||typeof r!=="object"||Array.isArray(r)))throw Error("STABLE4_LIVE_SIGNED_ROWS_INVALID");return x;}
async function exists(path:string){try{await stat(path);return true;}catch(e){if(e&&typeof e==="object"&&"code"in e&&e.code==="ENOENT")return false;throw e;}}
export async function atomicLiveState(path:string,value:unknown):Promise<void>{
 const tmp=path+"."+process.pid+"."+randomUUID()+".tmp";
 await writeFile(tmp,JSON.stringify(value)+"\n",{flag:"wx",mode:0o660});
 const f=await open(tmp,"r+");try{await f.sync();}finally{await f.close();}
 await rename(tmp,path);
 if(process.platform==="linux"){const d=await open(dirname(path),"r");try{await d.sync();}finally{await d.close();}}
}
export class Stable4LiveDdWriter{
 readonly ledgerPath:string;readonly bookPath:string;readonly intentPath:string;
 private readonly manualCloseOrders = new Map<Stable4ManualCloseProof, Row>();
 constructor(readonly directory:string,readonly baseline:LiveDdBaseline,readonly client:Stable4ReadOnlyAccountClient,
 readonly manualCloses: readonly Stable4ManualCloseProof[] = [],
 readonly operatorRoundTrips: readonly Stable4OperatorRoundTrip[] = [],
 readonly enableExternalReconciliation=false){
  this.ledgerPath=join(directory,"dd-ledger.json");this.bookPath=join(directory,"private-book.json");this.intentPath=join(directory,"intents.jsonl");
 }
 private async load(){
  await mkdir(this.directory,{recursive:true,mode:0o770});
  const hasLedger=await exists(this.ledgerPath),hasBook=await exists(this.bookPath);
  if(hasLedger&&!hasBook)throw Error("STABLE4_LIVE_DD_STATE_PAIR_INCOMPLETE");
  const book:Book=hasBook?JSON.parse(await readFile(this.bookPath,"utf8")):{schema:"stable4-live-private-book/v1",baselineAt:this.baseline.atMs,orders:{},fills:{},income:{},incomeFetchedUntil:this.baseline.atMs,tradeCursors:{},committedExternalFlow:0};
  if(book.schema!=="stable4-live-private-book/v1"||book.baselineAt!==this.baseline.atMs||!Number.isFinite(book.committedExternalFlow)
    ||!Number.isFinite(book.committedOperatorPnlUsd??0))throw Error("STABLE4_LIVE_DD_BOOK_INVALID");
  const initial:RunnerDdObservation={atMs:this.baseline.atMs,exactReleaseSha:this.baseline.releaseSha,
   proofId:"baseline:"+createHash("sha256").update(JSON.stringify(this.baseline)).digest("hex"),accountEquityUsd:this.baseline.equityUsd,externalNetFlowUsd:0,
   netMtmPnlUsd:Object.fromEntries(RUNNER_DD_IDS.map(r=>[r,0])) as RunnerDdObservation["netMtmPnlUsd"],provenance:"SIGNED_ACCOUNT_MARK_AND_RUNNER_LEDGER_RECONCILED"};
  // The private accounting book and its DD snapshot commit atomically together.
  // Publishing the read-only snapshot may be recovered after power loss.
  if(hasBook&&!book.committedLedger)throw Error("STABLE4_LIVE_DD_COMMITTED_SNAPSHOT_MISSING");
  if(book.committedLedger){
   let publish=!hasLedger;
   const committed=Stable4CumulativeDdLedger.restore(book.committedLedger);
   if(hasLedger){
    const publicSnapshot=Stable4CumulativeDdLedger.restore(JSON.parse(await readFile(this.ledgerPath,"utf8")) as Stable4CumulativeDdSnapshot);
    if(publicSnapshot.state().updatedAt>committed.state().updatedAt)throw Error("STABLE4_LIVE_DD_CHECKPOINT_ROLLBACK");
    publish=publicSnapshot.state().updatedAt<committed.state().updatedAt;
   }
   if(publish)await atomicLiveState(this.ledgerPath,{...book.committedLedger,liveEvidence:{...book.committedLedger.liveEvidence,status:"RECONCILING"}});
  }
  const ledger=book.committedLedger?Stable4CumulativeDdLedger.restore(book.committedLedger):new Stable4CumulativeDdLedger(initial);
  return {book,ledger};
 }
 private async income(from:number,to:number,depth=0):Promise<Row[]>{
  if(from>to)return [];
  const data=rows(await this.client.getIncomeHistory({startTime:from,endTime:to,limit:1000}));
  if(data.length<1000)return data;
  if(from===to||depth>32)throw Error("STABLE4_LIVE_INCOME_WINDOW_NOT_COMPLETE");
  const middle=Math.floor((from+to)/2);
  return [...await this.income(from,middle,depth+1),...await this.income(middle+1,to,depth+1)];
 }
 private rememberTrade(book: Book, symbol: string, trade: Row): bigint {
  if (trade.symbol !== symbol) throw Error("STABLE4_LIVE_TRADE_SYMBOL_MISMATCH");
  const id = exactVenueId(trade.id);
  const key = symbol + "|" + id;
  if (book.fills[key] && JSON.stringify(book.fills[key]) !== JSON.stringify(trade)) {
   throw Error("STABLE4_LIVE_TRADE_CHANGED");
  }
  book.fills[key] = trade;
  return BigInt(id);
 }

 private async bootstrapTrades(book: Book, symbol: string, atMs: number) {
  const previous = book.tradeScannedThrough?.[symbol] ?? this.baseline.atMs;
  if (!Number.isSafeInteger(previous) || previous < this.baseline.atMs || previous > atMs) {
   throw Error("STABLE4_LIVE_TRADE_CHECKPOINT_INVALID");
  }
  let requests = 0;
  let latestId: bigint | undefined;
  const readWindow = async (startTime: number, endTime: number): Promise<void> => {
   if (++requests > 100) throw Error("STABLE4_LIVE_TRADE_PAGINATION_INCOMPLETE");
   const trades = rows(await this.client.getUserTrades(symbol, {startTime, endTime, limit: TRADE_PAGE_SIZE}));
   if (trades.length >= TRADE_PAGE_SIZE) {
    if (startTime === endTime) throw Error("STABLE4_LIVE_TRADE_WINDOW_NOT_COMPLETE");
    const middle = startTime + Math.floor((endTime - startTime) / 2);
    await readWindow(startTime, middle);
    await readWindow(middle + 1, endTime);
    return;
   }
   for (const trade of trades) {
    if (typeof trade.time !== "number" || !Number.isSafeInteger(trade.time)
        || trade.time < startTime || trade.time > endTime) {
     throw Error("STABLE4_LIVE_TRADE_OUTSIDE_REQUESTED_WINDOW");
    }
    const id = this.rememberTrade(book, symbol, trade);
    if (latestId === undefined || id > latestId) latestId = id;
   }
  };
  // Aster can return an empty page for a start-only request on an older baseline.
  const first = Math.max(this.baseline.atMs + 1, previous - TRADE_SCAN_OVERLAP_MS);
  for (let start = first; start <= atMs; start += MAX_TRADE_WINDOW_MS) {
   await readWindow(start, Math.min(atMs, start + MAX_TRADE_WINDOW_MS - 1));
  }
  if (latestId === undefined) {
   (book.tradeScannedThrough ??= {})[symbol] = atMs;
  } else {
   book.tradeCursors[symbol] = (latestId + 1n).toString();
   if (book.tradeScannedThrough) delete book.tradeScannedThrough[symbol];
  }
 }

 private async setEntryHold() {
  if (!await exists(this.ledgerPath)) return;
  const snapshot = JSON.parse(await readFile(this.ledgerPath,"utf8"));
  if (snapshot.liveEvidence?.status !== "UNRECONCILED")
   await atomicLiveState(this.ledgerPath,{...snapshot,liveEvidence:{...snapshot.liveEvidence,status:"UNRECONCILED"}});
 }

 private async readIntentJournal() {
  if (!this.enableExternalReconciliation)
   return Buffer.from(await exists(this.intentPath) ? await readFile(this.intentPath,"utf8") : "");
  // This is the same file that each live submitter fsyncs before creating exposure.
  const journal = await open(this.intentPath,constants.O_RDONLY|constants.O_NOFOLLOW);
  try {
   const meta=await journal.stat();
   if(!meta.isFile()||meta.size>8_000_000||(process.platform!=="win32"&&((meta.mode&0o007)!==0||meta.uid!==process.getuid?.())))
    throw Error("STABLE4_LIVE_INTENT_JOURNAL_UNSAFE");
   const bytes=await journal.readFile();
   if(bytes.length>8_000_000||!bytes.length||bytes.at(-1)!==10)
    throw Error("STABLE4_LIVE_INTENT_JOURNAL_INCOMPLETE");
   return bytes;
  } finally {await journal.close();}
 }

 private async readExternalOrders(
  book:Book, atMs:number, orders:LiveOwnedOrder[], fills:Row[], intentBytes:Buffer,
  intents:Map<string,Stable4LiveIntent>,
 ):Promise<Map<string,Stable4ExternalOrder>|undefined> {
  const checkpoint=book.externalReconciliation;
  if (!this.enableExternalReconciliation || !checkpoint) return undefined;
  if (!this.client.getOpenOrders || !this.client.getOrderByVenueId)
   throw Error("STABLE4_LIVE_SIGNED_EXTERNAL_READS_REQUIRED");

  const known=new Set(orders.map(o=>o.symbol+"|"+o.orderId));
  for (const key of verifiedOperatorOrders(this.operatorRoundTrips,fills.filter(f=>Number(f.time)<=atMs)).keys())
   known.add(key);
  const unknown=new Map<string,Row[]>();
  for (const f of fills) {
   if (Number(f.time)<=this.baseline.atMs||Number(f.time)>atMs) continue;
   const key=String(f.symbol)+"|"+exactVenueId(f.orderId);
   if (known.has(key)) continue;
   const group=unknown.get(key)??[];
   group.push(f);
   unknown.set(key,group);
  }
  const cachedOrders=book.externalOrders??{};
  for (const key of checkpoint.settledKeys) {
   if (!unknown.has(key)) throw Error("STABLE4_LIVE_EXTERNAL_ORDER_HISTORY_CONFLICT");
  }
  for (const key of Object.keys(cachedOrders)) {
   if (unknown.has(key)) continue;
   // A confirmed Runner order can supersede an uncommitted receipt when a
   // submission became visible during the previous signed reconciliation.
   if (!known.has(key)||!fills.some(f=>String(f.symbol)+"|"+exactVenueId(f.orderId)===key))
    throw Error("STABLE4_LIVE_EXTERNAL_ORDER_HISTORY_CONFLICT");
   delete cachedOrders[key];
  }
  const requiresConfirmation=unknown.size!==checkpoint.settledKeys.length;
  if(requiresConfirmation)await this.setEntryHold();

  const verified=new Map<string,Stable4ExternalOrder>();
  const pendingSymbols=new Set<string>();
  const settledKeys=new Set(checkpoint.settledKeys);
  let newReads=0;
  for (const [key,group] of unknown) {
   const fill=group[0],symbol=String(fill.symbol),id=exactVenueId(fill.orderId);
   if (!/^[A-Z0-9_]+USDT$/.test(symbol) || typeof fill.time!=="number" || fill.time<=checkpoint.since)
    throw Error("STABLE4_LIVE_EXTERNAL_ORDER_BEFORE_ATTESTED_WINDOW");
   const cached=cachedOrders[key];
   if(!cached&&++newReads>8)throw Error("STABLE4_LIVE_EXTERNAL_ORDER_SCAN_PENDING");
   if (cached && (cached.symbol!==symbol || cached.orderId!==id))
    throw Error("STABLE4_LIVE_EXTERNAL_ORDER_HISTORY_CONFLICT");
   const proof=cached??attestStable4ExternalOrder(
    await this.client.getOrderByVenueId(symbol,id),symbol,id,group,checkpoint.since,atMs,
   );
   if(cached)verifyStable4ExternalOrderFills(proof,group,checkpoint.since,atMs);
   if(intents.has(symbol+"|"+proof.clientOrderId))throw Error("STABLE4_LIVE_EXTERNAL_ORDER_RUNNER_INTENT");
   if(!settledKeys.has(key))pendingSymbols.add(symbol);
   verified.set(key,proof);
   // Preliminary receipts can be resumed after rate limits or a restart. A
   // later mark still has to validate the exact fills and latest intent file.
   (book.externalOrders??={})[key]=proof;
  }
  if(requiresConfirmation){
   const open=rows(await this.client.getOpenOrders());
   // Check pending activity on newly observed symbols without treating
   // another symbol's resident STOP as a manual order.
   if(open.some(row=>typeof row.symbol!=="string"||!row.symbol||pendingSymbols.has(row.symbol)))
    throw Error("STABLE4_LIVE_EXTERNAL_ORDER_PENDING_OR_STOP_UNVERIFIED");
   if(!(await this.readIntentJournal()).equals(intentBytes))
    throw Error("STABLE4_LIVE_INTENT_JOURNAL_MOVED");
  }
  book.externalOrders=Object.fromEntries(verified);
  return verified;
 }

 async step(atMs=Date.now()){
  try{return await this.advance(atMs);}
  catch(error){
   await this.setEntryHold();
   throw error;
  }
 }
 private async advance(atMs:number){
  const {book,ledger}=await this.load();
  if(!Number.isSafeInteger(atMs)||atMs<=ledger.state().updatedAt)throw Error("STABLE4_LIVE_DD_CLOCK_NOT_ADVANCED");
  const intentBytes=await this.readIntentJournal();
  const checkpoint=book.externalReconciliation;
  if(this.enableExternalReconciliation&&checkpoint&&(!Number.isSafeInteger(checkpoint.since)
    ||checkpoint.since<=this.baseline.atMs||checkpoint.since>=atMs||!Number.isSafeInteger(checkpoint.intentBytes)
    ||checkpoint.intentBytes<=0||checkpoint.intentBytes>intentBytes.length
    ||!Array.isArray(checkpoint.settledKeys)||new Set(checkpoint.settledKeys).size!==checkpoint.settledKeys.length
    ||intentDigest(intentBytes.subarray(0,checkpoint.intentBytes))!==checkpoint.intentSha256))
   throw Error("STABLE4_LIVE_INTENT_JOURNAL_CHECKPOINT_CHANGED");
  const text=intentBytes.toString("utf8");
  const intents=new Map<string,Stable4LiveIntent>();
  for(const line of text.split("\n").filter(Boolean)){
   const x=JSON.parse(line) as Stable4LiveIntent;
   if(x.schema!=="stable4-live-order-intent/v1"||!RUNNER_DD_IDS.includes(x.runner)||!Number.isSafeInteger(x.atMs)
     ||!(/^[A-Z0-9_]+USDT$/.test(x.symbol))||typeof x.clientOrderId!=="string"||!/^[A-Za-z0-9_.:/-]{1,128}$/.test(x.clientOrderId)
     ||!["BUY","SELL"].includes(x.side)||typeof x.reduceOnly!=="boolean")throw Error("STABLE4_LIVE_INTENT_INVALID");
   if(x.atMs<=this.baseline.atMs)continue;
   const key=x.symbol+"|"+x.clientOrderId,old=intents.get(key);
   if(old&&(old.runner!==x.runner||old.reduceOnly!==x.reduceOnly||old.side!==x.side))throw Error("STABLE4_LIVE_INTENT_OWNER_CONFLICT");
   intents.set(key,x);
  }
  for(const [key,intent]of intents){
   if(book.orders[key])continue;
   let order:unknown;
   try{order=await this.client.getOrder(intent.symbol,intent.clientOrderId);}
   catch(e){if(e&&typeof e==="object"&&"code"in e&&Number(e.code)===-2013)continue;throw e;}
   if(!order||typeof order!=="object"||Array.isArray(order))throw Error("STABLE4_LIVE_ORDER_READBACK_INVALID");
   const o=order as Row;
   if(String(o.symbol)!==intent.symbol||String(o.clientOrderId)!==intent.clientOrderId)throw Error("STABLE4_LIVE_ORDER_READBACK_OWNER_MISMATCH");
   book.orders[key]={runner:intent.runner,symbol:intent.symbol,clientOrderId:intent.clientOrderId,orderId:exactVenueId(o.orderId),reduceOnly:intent.reduceOnly};
  }
  const symbols=new Set([...intents.values()].map(x=>x.symbol));
  const from=book.backfillFrom??Math.max(this.baseline.atMs+1,Math.min(book.incomeFetchedUntil,ledger.state().updatedAt)-300000);
  for(const row of await this.income(from,atMs)){
   const id=exactVenueId(row.tranId),key=[id,row.incomeType,row.symbol||""].join("|");
   if(book.income[key]&&JSON.stringify(book.income[key])!==JSON.stringify(row))throw Error("STABLE4_LIVE_INCOME_CHANGED");
   book.income[key]=row;
  }
  book.incomeFetchedUntil=atMs;
  const [balanceRaw,positionRaw]=await Promise.all([this.client.getBalances(),this.client.getPositions()]);
  const wallet=readStable4DdWallet(balanceRaw),positions=rows(positionRaw);
  if(wallet.retainedUsdfDust!==this.baseline.retainedUsdfDust)throw Error("STABLE4_LIVE_USDF_DUST_CHANGED");
  for(const trip of this.operatorRoundTrips)symbols.add(trip.symbol);
  if(this.enableExternalReconciliation){
   // Fees and realized PnL reveal even a manual round trip completed between
   // two position snapshots. An unknown live symbol also requires signed fills.
   for(const row of Object.values(book.income)){
    if(Number(row.time)>=from&&Number(row.time)<=atMs&&["COMMISSION","REALIZED_PNL","FUNDING_FEE"].includes(String(row.incomeType))
       &&typeof row.symbol==="string"&&/^[A-Z0-9_]+USDT$/.test(row.symbol))symbols.add(row.symbol);
   }
   for(const p of positions)if(Number(p.positionAmt)!==0&&typeof p.symbol==="string")symbols.add(p.symbol);
   if(checkpoint){
    const tracked=new Set(Object.values(book.orders).map(o=>o.symbol+"|"+o.orderId));
    for(const f of Object.values(book.fills))
     if(Number(f.time)>checkpoint.since&&!tracked.has(String(f.symbol)+"|"+exactVenueId(f.orderId))
        &&!book.externalOrders?.[String(f.symbol)+"|"+exactVenueId(f.orderId)])symbols.add(String(f.symbol));
   }
   // If the last mark was held, keep looking for further fills on any account
   // activity that has not yet been committed as a completed cycle.
   if(checkpoint&&Object.keys(book.externalOrders??{}).length!==checkpoint.settledKeys.length)
    for(const proof of Object.values(book.externalOrders??{}))symbols.add(proof.symbol);
  }
  for(const symbol of symbols){
   let cursor = book.tradeCursors[symbol];
   if (!cursor) {
    await this.bootstrapTrades(book, symbol, atMs);
    continue;
   }
   for (let page = 0; page < 100; page++) {
    const data = rows(await this.client.getUserTrades(symbol, {fromId: cursor, limit: TRADE_PAGE_SIZE}));
    let maximum: bigint | undefined;
    for (const trade of data) {
     const id = this.rememberTrade(book, symbol, trade);
     if (maximum === undefined || id > maximum) maximum = id;
    }
    if (maximum !== undefined) {
     const next = (maximum + 1n).toString();
     if (BigInt(next) <= BigInt(cursor)) throw Error("STABLE4_LIVE_TRADE_CURSOR_NOT_ADVANCED");
     cursor = next;
     book.tradeCursors[symbol] = next;
    }
    if (data.length < TRADE_PAGE_SIZE) break;
    if (page === 99) throw Error("STABLE4_LIVE_TRADE_PAGINATION_INCOMPLETE");
   }
  }
  try{
   const orders=Object.values(book.orders);
   const fills=Object.values(book.fills);
   for (const proof of this.manualCloses) {
    const order = this.manualCloseOrders.get(proof) ?? await this.client.getOrder(proof.symbol, proof.clientOrderId) as Row;
    orders.push(verifyStable4ManualClose(proof, order, fills));
    this.manualCloseOrders.set(proof, order);
   }
   const externalOrders=await this.readExternalOrders(book,atMs,orders,fills,intentBytes,intents);
   const result=reconcileStable4LiveMark({baseline:this.baseline,atMs,walletBalance:wallet.usdtWalletBalance,
    orders,fills,income:Object.values(book.income),positions,operatorRoundTrips:this.operatorRoundTrips,externalOrders});
   if(this.enableExternalReconciliation&&!checkpoint){
    if(!this.client.getOpenOrders||!this.client.getOrderByVenueId)
     throw Error("STABLE4_LIVE_SIGNED_EXTERNAL_READS_REQUIRED");
    if(result.openPositions!==0||rows(await this.client.getOpenOrders()).length!==0
       ||!(await this.readIntentJournal()).equals(intentBytes))
     throw Error("STABLE4_LIVE_EXTERNAL_RECONCILIATION_BASELINE_NOT_FLAT");
    book.externalReconciliation={since:atMs,intentBytes:intentBytes.length,intentSha256:intentDigest(intentBytes),settledKeys:[]};
   }else if(checkpoint&&externalOrders){
    book.externalReconciliation={...checkpoint,intentBytes:intentBytes.length,
     intentSha256:intentDigest(intentBytes),settledKeys:[...externalOrders.keys()]};
   }
   const observation={...result.observation,
    externalNetFlowUsd:result.cumulativeExternalFlowUsd-book.committedExternalFlow,
    operatorPnlDeltaUsd:result.cumulativeOperatorPnlUsd-(book.committedOperatorPnlUsd??0)};
   ledger.update(observation);
   book.committedExternalFlow=result.cumulativeExternalFlowUsd;
   book.committedOperatorPnlUsd=result.cumulativeOperatorPnlUsd;
   delete book.backfillFrom;
   book.committedLedger={...ledger.snapshot(),liveEvidence:{source:"SIGNED_LIVE_ACCOUNT_MTM_SINCE_BASELINE",status:"RECONCILED",baselineAt:this.baseline.atMs,
    writerPid:process.pid,openPositions:result.openPositions,ownedFills:result.ownedFills,operatorFills:result.operatorFills,
    externalFills:result.externalFills,externalReconciliationSince:book.externalReconciliation?.since,incomeRows:result.incomeRows}};
   await atomicLiveState(this.bookPath,book);
   await atomicLiveState(this.ledgerPath,book.committedLedger);
   return {status:"RECONCILED",atMs,openPositions:result.openPositions,ownedFills:result.ownedFills,operatorFills:result.operatorFills,externalFills:result.externalFills,incomeRows:result.incomeRows};
  }catch(error){
   book.backfillFrom=this.baseline.atMs+1;
   await atomicLiveState(this.bookPath,book);
   await this.setEntryHold();
   throw error;
  }
 }
}
