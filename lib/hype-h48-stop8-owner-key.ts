/**
 * Independent HP key trust for the fixed production reader and blocked issuer.
 * Pin SHA-256 of Ed25519 SPKI DER (not PEM formatting) in reviewed source only,
 * after official HP and protected-Environment provenance is independently
 * reconciled. Never derive trust by copying/hash-reading the legacy VPS key.
 */
import {createHash,createPublicKey} from "node:crypto";
import {H48_OWNER_PUBKEY} from "./hype-h48-stop8-root-layout";
import {readH48Stop8RootArtifact} from "./hype-h48-stop8-protected-input";

export const H48_STOP8_REVIEWED_OWNER_KEY_SPKI_SHA256:string|null=null;
const fail=(why:string):never=>{throw Error("H48_STOP8_OWNER_KEY:"+why)};
function requirePin(pin:string|null):string{
 if(typeof pin!=="string"||!/^[a-f0-9]{64}$/.test(pin))fail("OWNER_PUBLIC_KEY_PIN_NOT_REVIEWED");
 return pin as string;
}
/** Pure verifier. The caller supplies an independently trusted pin.
 * Production uses only readH48Stop8OwnerPublicKey(), without arguments. */
export function attestH48Stop8OwnerPublicKey(pem:Uint8Array,reviewedSpkiSha256:string|null){
 const pin=requirePin(reviewedSpkiSha256),bytes=Buffer.from(pem);
 const text=bytes.toString("utf8").replace(/\r\n/g,"\n");
 if(bytes.length<1||bytes.length>16384
  ||!/^-----BEGIN PUBLIC KEY-----\n[A-Za-z0-9+/=\n]+\n-----END PUBLIC KEY-----\n?$/.test(text))
  fail("OWNER_PUBLIC_KEY_FORMAT");
 let key;
 try{key=createPublicKey(text)}catch{fail("OWNER_PUBLIC_KEY_FORMAT")}
 if(key!.asymmetricKeyType!=="ed25519")fail("OWNER_PUBLIC_KEY_ED25519_REQUIRED");
 const digest=createHash("sha256").update(key!.export({format:"der",type:"spki"})).digest("hex");
 if(digest!==pin)fail("OWNER_PUBLIC_KEY_DIGEST_MISMATCH");
 return bytes;
}
export async function readH48Stop8OwnerPublicKey(){
 // Fail before touching disk when the independent trust anchor is unavailable.
 const pin=requirePin(H48_STOP8_REVIEWED_OWNER_KEY_SPKI_SHA256);
 return attestH48Stop8OwnerPublicKey(await readH48Stop8RootArtifact(H48_OWNER_PUBKEY),pin);
}
