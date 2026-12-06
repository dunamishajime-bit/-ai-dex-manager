/** Read-only protected file checks shared by the blocked issuer and isolated Linux tests.
 * No approval, signing, publication, network or order functionality.
 */
import {constants} from "node:fs";
import {open,lstat} from "node:fs/promises";
import {dirname} from "node:path";
const fail=(why:string):never=>{throw Error("H48_ROOT_CERT_ISSUER:"+why)};
export async function directory(path:string,requirePublicTraversal=false):Promise<void>{
 const s=await lstat(path);
 if(!s.isDirectory()||s.isSymbolicLink()||s.uid!==0||s.gid!==0||(s.mode&0o022)!==0)fail("UNTRUSTED_DIRECTORY");
 if(requirePublicTraversal&&(s.mode&0o001)===0)fail("PUBLIC_DIRECTORY_NOT_TRAVERSABLE");
 if(path!=="/")await directory(dirname(path),requirePublicTraversal);
}
/** Enforce the distinct public and private directory modes without mutation. */
export async function directoryWithMode(path:string,mode:0o700|0o755){
 if(mode!==0o700&&mode!==0o755)fail("DIRECTORY_MODE_INVALID");
 await directory(path,mode===0o755);
 if(((await lstat(path)).mode&0o7777)!==mode)fail("UNEXPECTED_DIRECTORY_MODE");
}
async function protectedFile(path:string,limit:number,published:boolean){
 await directory(dirname(path),published);
 const f=await open(path,constants.O_RDONLY|constants.O_NOFOLLOW|constants.O_NONBLOCK);
 try{
  const a=await f.stat();if(!a.isFile()||a.uid!==0||a.gid!==0||(a.mode&0o222)!==0||a.nlink!==1||a.size<1||a.size>limit)fail("UNTRUSTED_INPUT_FILE");
  if(published&&(a.mode&0o004)===0)fail("PUBLIC_ARTIFACT_NOT_READABLE");
  const b=await f.readFile(),c=await f.stat();
  if(a.dev!==c.dev||a.ino!==c.ino||a.uid!==c.uid||a.gid!==c.gid||a.mode!==c.mode||a.nlink!==c.nlink||a.size!==c.size||a.mtimeMs!==c.mtimeMs||a.ctimeMs!==c.ctimeMs||b.length!==a.size)fail("INPUT_CHANGED");
  return b;
 }finally{await f.close()}
}

/** Private issuance inputs remain inaccessible to an ordinary Runner. */
export function immutable(path:string,limit:number){return protectedFile(path,limit,false)}

/** Runtime certificate, plan, receipt, owner key and permit readback must
 * enforce the same protected filesystem checks as the issuer. All these
 * artifacts must be readable/traversable by the non-root Runner, including
 * when preflight itself runs as root. Bounded 16 KiB representation. Read-only;
 * does not grant authority and does not accept alternate production paths.
 */
export function readH48Stop8RootArtifact(path:string){
 return protectedFile(path,16384,true);
}
