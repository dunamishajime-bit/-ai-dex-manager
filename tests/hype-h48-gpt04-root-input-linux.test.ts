import {test} from "node:test";
import assert from "node:assert/strict";
import {mkdtemp,mkdir,readFile,writeFile,chmod,chown,link,symlink,rm} from "node:fs/promises";
import {join,resolve} from "node:path";
import {pathToFileURL} from "node:url";
import {execFileSync} from "node:child_process";
import {directory,directoryWithMode,immutable,readH48Stop8RootArtifact} from "../lib/hype-h48-stop8-protected-input";

const rootLinux=process.platform==="linux"&&process.getuid?.()===0&&process.getgid?.()===0;
const fixture=async(fn:(dir:string)=>Promise<void>)=>{
 // The entire ancestor chain must be root-owned and not group/other writable.
 // Never use any production staging, certificate, receipt or key path.
 const dir=await mkdtemp("/root/h48-gpt04-isolated-input-");
 try{await chmod(dir,0o700);await fn(dir)}finally{await rm(dir,{recursive:true,force:true})}
};
const publicFixture=async(fn:(dir:string)=>Promise<void>)=>{
 // Isolated CI path: unlike /root, every ancestor is traversable by the Runner UID.
 const dir=await mkdtemp("/var/lib/h48-gpt04-isolated-public-");
 try{await chmod(dir,0o755);await fn(dir)}finally{await rm(dir,{recursive:true,force:true})}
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

test("Runtime readback accepts bounded root-owned artifact and rejects oversized or hardlinked data",options,()=>publicFixture(async d=>{
 const p=await immutableFile(d);
 assert.equal((await readH48Stop8RootArtifact(p)).toString(),"offline fixture");
 const large=join(d,"large");await writeFile(large,Buffer.alloc(16385),{mode:0o444});
 await assert.rejects(readH48Stop8RootArtifact(large),/UNTRUSTED_INPUT_FILE/);
 await link(p,join(d,"duplicate"));
 await assert.rejects(readH48Stop8RootArtifact(p),/UNTRUSTED_INPUT_FILE/);
}));
test("Runtime readback rejects mutable and symlink ancestor paths",options,()=>publicFixture(async d=>{
 const a=join(d,"ancestor");await mkdir(a,{mode:0o700});const p=await immutableFile(a);
 const alias=join(d,"alias");await symlink(a,alias);
 await assert.rejects(readH48Stop8RootArtifact(join(alias,"fixture")),/UNTRUSTED_DIRECTORY/);
 await chmod(a,0o770);
 await assert.rejects(readH48Stop8RootArtifact(p),/UNTRUSTED_DIRECTORY/);
}));

test("Root-run runtime preflight rejects a private ancestor that the Runner cannot traverse",options,()=>publicFixture(async d=>{
 const hidden=join(d,"private");await mkdir(hidden,{mode:0o700});
 const p=await immutableFile(hidden);
 assert.equal((await immutable(p,128)).toString(),"offline fixture");
 await assert.rejects(readH48Stop8RootArtifact(p),/PUBLIC_DIRECTORY_NOT_TRAVERSABLE/);
}));
test("Root-run runtime preflight rejects a private file even under public ancestors",options,()=>publicFixture(async d=>{
 const p=await immutableFile(d);await chmod(p,0o400);
 assert.equal((await immutable(p,128)).toString(),"offline fixture");
 await assert.rejects(readH48Stop8RootArtifact(p),/PUBLIC_ARTIFACT_NOT_READABLE/);
}));
test("Non-root Runner reads public artifacts but cannot read private issuance inputs",options,()=>publicFixture(async d=>{
 const published=await immutableFile(d,"public-artifact");
 const hidden=join(d,"private");await mkdir(hidden,{mode:0o700});
 const staged=await immutableFile(hidden,"owner-token-fixture");
 // Execute the exact production source using Node type stripping. The hosted
 // runner home is private to its owner, so do not traverse it as UID 65534.
 const readerPath=join(d,"protected-input.mts");
 await writeFile(readerPath,await readFile(resolve("lib/hype-h48-stop8-protected-input.ts")),{mode:0o444});
 const reader=pathToFileURL(readerPath).href;
 const code=[
  "import assert from 'node:assert/strict';",
  "import {readFile} from 'node:fs/promises';",
  "import {readH48Stop8RootArtifact} from "+JSON.stringify(reader)+";",
  "assert.equal(process.getuid(),65534);assert.equal(process.getgid(),65534);",
  "const bytes=await readH48Stop8RootArtifact("+JSON.stringify(published)+");",
  "await assert.rejects(readFile("+JSON.stringify(staged)+"),{code:'EACCES'});",
  "process.stdout.write(bytes);",
 ].join("\n");
 const out=execFileSync(process.execPath,["--experimental-strip-types","--input-type=module","-e",code],{
  uid:65534,gid:65534,cwd:d,env:{PATH:process.env.PATH,NODE_ENV:"test"},encoding:"utf8",timeout:10000,
 });
 assert.equal(out,"offline fixture");
}));

test("Layout checks reject public/private directory mode drift",options,()=>publicFixture(async d=>{
 await directoryWithMode(d,0o755);
 await assert.rejects(directoryWithMode(d,0o700),/UNEXPECTED_DIRECTORY_MODE/);
 const hidden=join(d,"private");await mkdir(hidden,{mode:0o700});
 await directoryWithMode(hidden,0o700);
 await chmod(hidden,0o710);
 await assert.rejects(directoryWithMode(hidden,0o700),/UNEXPECTED_DIRECTORY_MODE/);
 await assert.rejects(directoryWithMode(hidden,0o755),/PUBLIC_DIRECTORY_NOT_TRAVERSABLE/);
}));
