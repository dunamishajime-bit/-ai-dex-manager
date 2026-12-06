import {createHash} from "node:crypto";
import {mkdir, lstat, chown} from "node:fs/promises";
import {dirname, isAbsolute, join, resolve} from "node:path";
import {execFile} from "node:child_process";
import {promisify} from "node:util";

const local = new Map<string,bigint>();
const run=promisify(execFile);
// Production is Linux. flock is released by the kernel on exit or SIGKILL;
// a crashed Runner must never leave a lease that blocks every other Runner.
// Only a scope digest, clock and state path enter the helper: no credentials.
const PYTHON = String.raw`import fcntl,hashlib,json,os,stat,sys,time,uuid
directory,scope,now_text,local_text,timeout_text=sys.argv[1:]
lock_fd=None
try:
 now=int(now_text); prior_local=int(local_text); timeout=int(timeout_text)
 if now<=0 or timeout<1 or timeout>30000 or len(scope)!=64 or any(c not in "0123456789abcdef" for c in scope): raise ValueError("ASTER_NONCE_INPUT_INVALID")
 parent=os.lstat(directory)
 if not stat.S_ISDIR(parent.st_mode) or stat.S_ISLNK(parent.st_mode) or parent.st_mode&2: raise ValueError("ASTER_NONCE_DIRECTORY_UNSAFE")
 path=os.path.join(directory,scope+".json")
 lock_fd=os.open(path+".lock",os.O_RDWR|os.O_CREAT|os.O_NOFOLLOW,0o660)
 if not stat.S_ISREG(os.fstat(lock_fd).st_mode): raise ValueError("ASTER_NONCE_LOCK_UNSAFE")
 os.fchmod(lock_fd,0o660)
 if os.geteuid()==0: os.fchown(lock_fd,parent.st_uid,parent.st_gid)
 deadline=time.monotonic()+timeout/1000
 while True:
  try: fcntl.flock(lock_fd,fcntl.LOCK_EX|fcntl.LOCK_NB); break
  except BlockingIOError:
   if time.monotonic()>=deadline: raise ValueError("ASTER_NONCE_LOCK_BUSY")
   time.sleep(.003)
 previous=0
 try:
  fd=os.open(path,os.O_RDONLY|os.O_NOFOLLOW)
 except FileNotFoundError: fd=None
 if fd is not None:
  with os.fdopen(fd,"r",encoding="utf-8") as f:
   st=os.fstat(f.fileno())
   if not stat.S_ISREG(st.st_mode) or st.st_size>4096: raise ValueError("ASTER_NONCE_STATE_UNSAFE")
   try: row=json.load(f)
   except Exception: raise ValueError("ASTER_NONCE_STATE_INVALID")
   if not isinstance(row,dict): raise ValueError("ASTER_NONCE_STATE_INVALID")
   value=row.get("lastNonce")
   if row.get("schema")!="disdex-aster-signer-nonce/v1" or row.get("scopeSha256")!=scope or not isinstance(value,str) or not value.isdigit() or not 1<=len(value)<=20: raise ValueError("ASTER_NONCE_STATE_INVALID")
   previous=int(value)
 nonce=max(now*1000,previous+1,prior_local+1)
 if nonce>now*1000+55000000: raise ValueError("ASTER_NONCE_CLOCK_SKEW")
 temp=path+"."+uuid.uuid4().hex+".tmp"
 try:
  fd=os.open(temp,os.O_WRONLY|os.O_CREAT|os.O_EXCL|os.O_NOFOLLOW,0o660)
  with os.fdopen(fd,"w",encoding="utf-8") as f:
   os.fchmod(f.fileno(),0o660)
   if os.geteuid()==0: os.fchown(f.fileno(),parent.st_uid,parent.st_gid)
   json.dump({"schema":"disdex-aster-signer-nonce/v1","scopeSha256":scope,"lastNonce":str(nonce)},f)
   f.write("\n");f.flush();os.fsync(f.fileno())
  os.replace(temp,path)
  dfd=os.open(directory,os.O_RDONLY|os.O_DIRECTORY)
  try: os.fsync(dfd)
  finally: os.close(dfd)
 finally:
  try: os.unlink(temp)
  except FileNotFoundError: pass
 print(json.dumps({"nonce":str(nonce)}))
except Exception as error:
 msg=str(error)
 print(msg if msg.startswith("ASTER_NONCE_") else "ASTER_NONCE_STORAGE_FAILED",file=sys.stderr)
 sys.exit(1)
finally:
 if lock_fd is not None: os.close(lock_fd)
`;
export function asterNonceStateDirectory(env:Record<string,string|undefined>=process.env):string|undefined {
 const explicit=String(env.DISDEX_ASTER_NONCE_STATE_DIR||"").trim();
 if(explicit){if(!isAbsolute(explicit))throw Error("ASTER_NONCE_DIRECTORY_NOT_ABSOLUTE");return resolve(explicit);}
 const shared=String(env.DISDEX_ACCOUNT_LOCK_PATH||env.DISDEX_ASTER_GLOBAL_RATE_BUDGET_PATH||"").trim();
 if(!shared)return undefined;
 if(!isAbsolute(shared))throw Error("ASTER_NONCE_SHARED_PATH_NOT_ABSOLUTE");
 return join(dirname(shared),"aster-signer-nonces");
}
export async function nextAsterSignerNonce(input:{
 signer:string;chainId:number;stateDir?:string;nowMs?:number;lockTimeoutMs?:number;
}):Promise<string>{
 if(!/^0x[0-9a-f]{40}$/i.test(input.signer)||!Number.isSafeInteger(input.chainId)||input.chainId<=0)
  throw Error("ASTER_NONCE_SCOPE_INVALID");
 const scope=createHash("sha256").update(input.chainId+":"+input.signer.toLowerCase()).digest("hex");
 const now=input.nowMs??Date.now();
 if(!Number.isSafeInteger(now)||now<=0)throw Error("ASTER_NONCE_CLOCK_INVALID");
 const previous=local.get(scope)??0n;
 const directory=input.stateDir??asterNonceStateDirectory();
 if(directory===undefined){
  const micros=BigInt(now)*1000n,next=micros>previous?micros:previous+1n;
  if(next>micros+55_000_000n)throw Error("ASTER_NONCE_CLOCK_SKEW");
  local.set(scope,next);return next.toString();
 }
 if(process.platform!=="linux")throw Error("ASTER_NONCE_PERSISTENCE_LINUX_ONLY");
 if(!isAbsolute(directory))throw Error("ASTER_NONCE_DIRECTORY_NOT_ABSOLUTE");
 const dir=resolve(directory);
 let created=false;
 try {await mkdir(dir,{mode:0o770});created=true;}
 catch(e){if(!e||typeof e!=="object"||!("code" in e)||e.code!=="EEXIST")throw e;}
 if(created && process.getuid?.()===0){
  const parent=await lstat(dirname(dir));await chown(dir,parent.uid,parent.gid);
 }
 const meta=await lstat(dir);
 if(!meta.isDirectory()||meta.isSymbolicLink()||(meta.mode&0o002)!==0)throw Error("ASTER_NONCE_DIRECTORY_UNSAFE");
 const timeout=input.lockTimeoutMs??5000;
 if(!Number.isSafeInteger(timeout)||timeout<1||timeout>30_000)throw Error("ASTER_NONCE_LOCK_TIMEOUT_INVALID");
 let stdout:string;
 try {
  ({stdout}=await run("/usr/bin/python3",["-I","-c",PYTHON,dir,scope,String(now),previous.toString(),String(timeout)],
    {timeout:timeout+2000,maxBuffer:4096,encoding:"utf8",env:{PATH:"/usr/bin:/bin",PYTHONDONTWRITEBYTECODE:"1",NODE_ENV:"production"}}));
 }catch(e){
  const stderr=e&&typeof e==="object"&&"stderr" in e?String(e.stderr).trim():"";
  throw Error(/^ASTER_NONCE_[A-Z_]+$/.test(stderr)?stderr:"ASTER_NONCE_STORAGE_FAILED");
 }
 const value=JSON.parse(stdout).nonce;
 if(typeof value!=="string"||!/^\d{1,20}$/.test(value))throw Error("ASTER_NONCE_RESPONSE_INVALID");
 const next=BigInt(value);if(next>(local.get(scope)??0n))local.set(scope,next);
 return value;
}
