import {test} from "node:test";
import assert from "node:assert/strict";
import {createHash,generateKeyPairSync,sign,verify} from "node:crypto";
import {h48Stop8ArtifactPaths,h48Stop8IssuerInputPaths,checkH48Stop8RootLayout} from "../lib/hype-h48-stop8-root-layout";
import {attestH48Stop8OwnerPublicKey,readH48Stop8OwnerPublicKey} from "../lib/hype-h48-stop8-owner-key";

const source="a".repeat(40);
test("Fixed publication and issuance paths separate public evidence from private inputs",()=>{
 const artifacts=h48Stop8ArtifactPaths(source),input=h48Stop8IssuerInputPaths(source,"123");
 for(const name of ["plan","certificate","receipt","permit"] as const){
  assert.ok(artifacts[name].startsWith("/var/lib/disdex-h48-stop8/public/"));
 }
 assert.ok(artifacts.lock.startsWith("/var/lib/disdex-h48-stop8/private/"));
 for(const path of Object.values(input))assert.ok(path.startsWith("/var/lib/disdex-h48-stop8/private/"));
 assert.equal(new Set(Object.values(artifacts)).size,5);
 assert.notEqual(artifacts.plan,artifacts.certificate);
 assert.notEqual(h48Stop8ArtifactPaths("b".repeat(40)).certificate,artifacts.certificate);
 assert.notEqual(h48Stop8IssuerInputPaths(source,"124").approval,input.approval);
 assert.ok(Object.isFrozen(artifacts));assert.ok(Object.isFrozen(input));
});
test("Artifact identity rejects source and run traversal before deriving any path",()=>{
 for(const invalid of ["",source+"/../b",source.toUpperCase(),"a".repeat(39),"../"+source]){
  assert.throws(()=>h48Stop8ArtifactPaths(invalid),/SOURCE_SHA/);
  assert.throws(()=>h48Stop8IssuerInputPaths(invalid,"123"),/SOURCE_SHA/);
 }
 for(const invalid of ["","../123","1/2"," 123","1.0","1".repeat(21)]){
  assert.throws(()=>h48Stop8IssuerInputPaths(source,invalid),/RUN_ID/);
 }
});

const owner=generateKeyPairSync("ed25519");
const pem=Buffer.from(owner.publicKey.export({format:"pem",type:"spki"}));
const pin=createHash("sha256").update(owner.publicKey.export({format:"der",type:"spki"})).digest("hex");
test("Owner key pin binds Ed25519 SPKI identity across PEM line endings",()=>{
 assert.deepEqual(attestH48Stop8OwnerPublicKey(pem,pin),pem);
 const crlf=Buffer.from(pem.toString().replace(/\n/g,"\r\n"));
 assert.deepEqual(attestH48Stop8OwnerPublicKey(crlf,pin),crlf);
});
test("A substituted self-consistent signing key is rejected by the independent pin",()=>{
 const replacement=generateKeyPairSync("ed25519"),message=Buffer.from("isolated owner-key fixture");
 assert.equal(verify(null,message,replacement.publicKey,sign(null,message,replacement.privateKey)),true);
 const other=Buffer.from(replacement.publicKey.export({format:"pem",type:"spki"}));
 assert.throws(()=>attestH48Stop8OwnerPublicKey(other,pin),/OWNER_PUBLIC_KEY_DIGEST_MISMATCH/);
});
test("Missing or malformed pin, unsupported key and private-key material are rejected",()=>{
 for(const invalid of [null,"","f".repeat(63),"F".repeat(64)]){
  assert.throws(()=>attestH48Stop8OwnerPublicKey(pem,invalid),/OWNER_PUBLIC_KEY_PIN_NOT_REVIEWED/);
 }
 const other=generateKeyPairSync("ec",{namedCurve:"prime256v1"});
 const otherPem=Buffer.from(other.publicKey.export({format:"pem",type:"spki"}));
 const otherPin=createHash("sha256").update(other.publicKey.export({format:"der",type:"spki"})).digest("hex");
 assert.throws(()=>attestH48Stop8OwnerPublicKey(otherPem,otherPin),/OWNER_PUBLIC_KEY_ED25519_REQUIRED/);
 const privatePem=Buffer.from(owner.privateKey.export({format:"pem",type:"pkcs8"}));
 assert.throws(()=>attestH48Stop8OwnerPublicKey(privatePem,pin),/OWNER_PUBLIC_KEY_FORMAT/);
 assert.throws(()=>attestH48Stop8OwnerPublicKey(Buffer.concat([pem,pem]),pin),/OWNER_PUBLIC_KEY_FORMAT/);
 assert.throws(()=>attestH48Stop8OwnerPublicKey(Buffer.alloc(16385),pin),/OWNER_PUBLIC_KEY_FORMAT/);
});
test("Production key reader refuses the unreviewed pin before touching any filesystem path",async()=>{
 await assert.rejects(readH48Stop8OwnerPublicKey(),/OWNER_PUBLIC_KEY_PIN_NOT_REVIEWED/);
});
test("Private layout inspection requires Linux root before accessing fixed paths",
 {skip:process.platform==="linux"&&process.getuid?.()===0&&process.getgid?.()===0},async()=>{
 await assert.rejects(checkH48Stop8RootLayout(),/ROOT_LINUX_REQUIRED/);
});
