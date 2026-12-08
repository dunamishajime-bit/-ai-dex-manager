import { strict as assert } from "node:assert";
import { test } from "node:test";
import { listV4RunDirectories, removeV4RunDirectory } from "../lib/bt-verification/v4-storage";
import { createSyntheticV4Run } from "../lib/bt-verification/v4-workspace";

class Dir {
  kind = "directory";
  children = new Map<string, Dir | {kind:"file"; getFile:()=>Promise<Blob>}>();
  constructor(public name: string) {}
  async *entries() { yield* this.children.entries(); }
  async getDirectoryHandle(key:string) {
    const d = this.children.get(key);
    if (!(d instanceof Dir)) throw new DOMException("missing", "NotFoundError");
    return d;
  }
  async getFileHandle(key:string) {
    const d = this.children.get(key);
    if (!d || d instanceof Dir) throw new DOMException("missing", "NotFoundError");
    return d;
  }
  async removeEntry(key:string, options?:{recursive?:boolean}) {
    assert.notEqual(options?.recursive, true);
    const d=this.children.get(key);
    if (d instanceof Dir && d.children.size) throw new Error("nonempty");
    if (!this.children.delete(key)) throw new DOMException("missing","NotFoundError");
  }
  file(name:string, content:string) { this.children.set(name,{kind:"file",getFile:async()=>new Blob([content])}); }
  dir(name:string) {const d=new Dir(name);this.children.set(name,d);return d;}
}
const run = createSyntheticV4Run({endDate:"2026-12-07",months:3,seed:42,scenario:"range",initialJpy:10000,feeBps:5,slippageBps:0},"v4-delete-test");
const named = "2026-12-07_模擬_3か月_v4-delete-test";
const cast = (d:Dir) => d as unknown as FileSystemDirectoryHandle;
function fixture() {
  const root=new Dir("Backtests"), v4=root.dir("V4"), selected=v4.dir(named);
  selected.file("run.json",JSON.stringify(run));
  selected.file("summary.csv","summary");
  selected.file("trades.csv","trades");
  const neighbor=v4.dir("2026-12-06_過去_6か月_neighbor");neighbor.file("run.json","not touched");
  const notes=v4.dir("mine");notes.file("notes.txt","not touched");
  root.dir("KING").file("unrelated.txt","not touched");
  return {root,v4,selected,neighbor,notes};
}
test("lists intended exports, deletes only selected run",async()=>{
  const {root,v4,neighbor,notes}=fixture();
  const listed=await listV4RunDirectories(cast(root));
  assert.equal(listed.length,2);
  await removeV4RunDirectory(cast(root),named);
  assert.equal(v4.children.has(named),false);
  assert.equal(neighbor.children.size,1);
  assert.equal(notes.children.size,1);
  assert.ok(root.children.has("KING"));
});
test("leaves all files untouched when a user-added item exists",async()=>{
  const {root,selected}=fixture();
  selected.file("memo.txt","keep");
  await assert.rejects(removeV4RunDirectory(cast(root),named),/関係のない|追加/);
  assert.equal(selected.children.size,4);
});
test("refuses mismatched run JSON or traversal",async()=>{
  const {root,v4,selected}=fixture();
  selected.file("run.json",JSON.stringify({...run,id:"another-id"}));
  await assert.rejects(removeV4RunDirectory(cast(root),named),/一致/);
  await assert.rejects(removeV4RunDirectory(cast(root),"../KING"));
  assert.ok(v4.children.has(named));
  assert.equal(selected.children.size,3);
});
