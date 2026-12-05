import {test} from "node:test";
import assert from "node:assert/strict";
import {mkdtemp,mkdir,writeFile,chmod,chown,link,symlink,rm} from "node:fs/promises";
import {join} from "node:path";
import {execFileSync} from "node:child_process";
import {directory,immutable,readH48Stop8RootArtifact} from "../lib/hype-h48-stop8-protected-input";

const rootLinux=process.platform==="linux"&&process.getuid?.()===0&&process.getgid?.()===0;
const fixture=async(fn:(dir:string)=>Promise<void>)=>{
 // The entire ancestor chain must be root-owned and not group/other writable.
 // Never use any production staging, certificate, receipt or key path.
 const dir=await mkdtemp("/root/h48-gpt04-isolated-input-");
 try{await chmod(dir,0o700);await fn(dir)}finally{await rm(dir,{recursive:true,force:true})}
};
const immutableFile=async(dir:string,name="fixture")=>{
 const p=join(dir,name);await writeFile(p,"offline fixture",{mode:0o600});await chmod(p,0o444);return p;
};
const options={skip:!rootLinux};
test("Linux trusted root-owned fixture and exact readback",options,()=>fixture(async d=>{
 const p=await immutableFile(d);await directory(d);
 assert.equal((await immutable(p,128)).toString(),"offline fixture");
}));
test("Linux rejects group/other writable ancestor, even if leaf is private",options,()=>fixture(async d=>{
 const a=join(d,"ancestor"),b=join(a,"leaf");await mkdir(a,{mode:0o700});await mkdir(b,{mode:0o700});
 const p=await immutableFile(b);await chmod(a,0o770);
 await assert.rejects(immutable(p,128),/UNTRUSTED_DIRECTORY/);
}));
test("Linux rejects non-root UID and GID on directories",options,()=>fixture(async d=>{
 for(const [uid,gid] of [[65534,0],[0,65534]]){
  const a=join(d,"owner-"+uid+"-"+gid);await mkdir(a,{mode:0o700});await chown(a,uid,gid);
  await assert.rejects(directory(a),/UNTRUSTED_DIRECTORY/);
 }
}));
test("Linux rejects symlink ancestors and input symlinks",options,()=>fixture(async d=>{
 const a=join(d,"real");await mkdir(a,{mode:0o700});const p=await immutableFile(a);
 const alias=join(d,"alias");await symlink(a,alias);
 await assert.rejects(immutable(join(alias,"fixture"),128),/UNTRUSTED_DIRECTORY/);
 const fileAlias=join(d,"fileAlias");await symlink(p,fileAlias);
 await assert.rejects(immutable(fileAlias,128),{code:"ELOOP"});
}));
test("Linux rejects writable input, non-root file UID and GID",options,()=>fixture(async d=>{
 const p=await immutableFile(d);await chmod(p,0o644);
 await assert.rejects(immutable(p,128),/UNTRUSTED_INPUT_FILE/);
 await chmod(p,0o444);
 for(const [uid,gid] of [[65534,0],[0,65534]]){
  await chown(p,uid,gid);await assert.rejects(immutable(p,128),/UNTRUSTED_INPUT_FILE/);
 }
}));
test("Linux rejects multiply linked immutable input",options,()=>fixture(async d=>{
 const p=await immutableFile(d);await link(p,join(d,"hardlink"));
 await assert.rejects(immutable(p,128),/UNTRUSTED_INPUT_FILE/);
}));
test("Linux rejects empty and oversized input",options,()=>fixture(async d=>{
 const empty=join(d,"empty");await writeFile(empty,"",{mode:0o444});
 await assert.rejects(immutable(empty,128),/UNTRUSTED_INPUT_FILE/);
 const p=await immutableFile(d);await assert.rejects(immutable(p,1),/UNTRUSTED_INPUT_FILE/);
}));
test("Linux rejects directory and FIFO without blocking", {skip:!rootLinux,timeout:5000},()=>fixture(async d=>{
 await assert.rejects(immutable(d,128),/UNTRUSTED_INPUT_FILE/);
 const fifo=join(d,"fifo");execFileSync("mkfifo",[fifo]);await chmod(fifo,0o444);
 await assert.rejects(immutable(fifo,128),/UNTRUSTED_INPUT_FILE/);
}));

test("Runtime readback accepts bounded root-owned artifact and rejects oversized or hardlinked data",options,()=>fixture(async d=>{
 const p=await immutableFile(d);
 assert.equal((await readH48Stop8RootArtifact(p)).toString(),"offline fixture");
 const large=join(d,"large");await writeFile(large,Buffer.alloc(16385),{mode:0o444});
 await assert.rejects(readH48Stop8RootArtifact(large),/UNTRUSTED_INPUT_FILE/);
 await link(p,join(d,"duplicate"));
 await assert.rejects(readH48Stop8RootArtifact(p),/UNTRUSTED_INPUT_FILE/);
}));
test("Runtime readback rejects mutable and symlink ancestor paths",options,()=>fixture(async d=>{
 const a=join(d,"ancestor");await mkdir(a,{mode:0o700});const p=await immutableFile(a);
 const alias=join(d,"alias");await symlink(a,alias);
 await assert.rejects(readH48Stop8RootArtifact(join(alias,"fixture")),/UNTRUSTED_DIRECTORY/);
 await chmod(a,0o770);
 await assert.rejects(readH48Stop8RootArtifact(p),/UNTRUSTED_DIRECTORY/);
}));
