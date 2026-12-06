/**
 * Fixed H48 STOP8 filesystem contract. No environment/caller root override,
 * legacy fallback, provisioning, key migration, or order authority.
 */
import {directoryWithMode} from "./hype-h48-stop8-protected-input";

export const H48_STOP8_STATE_ROOT="/var/lib/disdex-h48-stop8" as const;
export const H48_STOP8_PUBLIC_DIR=H48_STOP8_STATE_ROOT+"/public";
export const H48_STOP8_PRIVATE_DIR=H48_STOP8_STATE_ROOT+"/private";
export const H48_STOP8_ROOT_DIR=H48_STOP8_PUBLIC_DIR+"/certificates";
export const H48_STOP8_RECEIPT_DIR=H48_STOP8_PUBLIC_DIR+"/receipts";
export const H48_OWNER_PUBKEY=H48_STOP8_PUBLIC_DIR+"/owner-approval-public.pem";
export const H48_STOP8_STAGE_DIR=H48_STOP8_PRIVATE_DIR+"/protected-input";
export const H48_STOP8_RELEASE_DIR=H48_STOP8_PRIVATE_DIR+"/reviewed-release";
export const H48_STOP8_LOCK_DIR=H48_STOP8_PRIVATE_DIR+"/issuance-locks";

const fail=(why:string):never=>{throw Error("H48_STOP8_ROOT_LAYOUT:"+why)};
const sourceIdentity=(sourceSha:string)=>{
 if(!/^[a-f0-9]{40}$/.test(sourceSha))fail("SOURCE_SHA");
};
export function h48Stop8ArtifactPaths(sourceSha:string){
 sourceIdentity(sourceSha);
 return Object.freeze({
  plan:H48_STOP8_ROOT_DIR+"/"+sourceSha+".plan.json",
  certificate:H48_STOP8_ROOT_DIR+"/"+sourceSha+".json",
  receipt:H48_STOP8_RECEIPT_DIR+"/"+sourceSha+".json",
  permit:H48_STOP8_ROOT_DIR+"/"+sourceSha+".order-enable.json",
  lock:H48_STOP8_LOCK_DIR+"/"+sourceSha+".lock",
 });
}
export function h48Stop8IssuerInputPaths(sourceSha:string,runId:string){
 sourceIdentity(sourceSha);
 if(!/^\d{1,20}$/.test(runId))fail("RUN_ID");
 const base=H48_STOP8_STAGE_DIR+"/"+sourceSha+"/"+runId;
 return Object.freeze({
  plan:base+"/plan.json",approval:base+"/approval.json",ownerToken:base+"/owner-token",
  reviewedRelease:H48_STOP8_RELEASE_DIR+"/"+sourceSha,
 });
}
const directories:ReadonlyArray<Readonly<{path:string;mode:0o700|0o755}>>=Object.freeze([
 {path:H48_STOP8_STATE_ROOT,mode:0o755},
 {path:H48_STOP8_PUBLIC_DIR,mode:0o755},
 {path:H48_STOP8_ROOT_DIR,mode:0o755},
 {path:H48_STOP8_RECEIPT_DIR,mode:0o755},
 {path:H48_STOP8_PRIVATE_DIR,mode:0o700},
 {path:H48_STOP8_STAGE_DIR,mode:0o700},
 {path:H48_STOP8_RELEASE_DIR,mode:0o700},
 {path:H48_STOP8_LOCK_DIR,mode:0o700},
].map(entry=>Object.freeze(entry as {path:string;mode:0o700|0o755})));

/** Inspect only. A future protected caller must run this before publication.
 * Does not create/chmod/chown directories or treat layout as approval. */
export async function checkH48Stop8RootLayout(){
 if(process.platform!=="linux"||process.getuid?.()!==0||process.getgid?.()!==0)fail("ROOT_LINUX_REQUIRED");
 for(const entry of directories){
  await directoryWithMode(entry.path,entry.mode);
 }
 return {status:"ROOT_LAYOUT_READBACK_VALID_NO_AUTHORITY" as const,
  productionChanged:false as const,ordersEnabled:false as const,orderAuthority:false as const};
}
