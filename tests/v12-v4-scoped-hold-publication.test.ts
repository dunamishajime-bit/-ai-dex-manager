import assert from "node:assert/strict";
import {createHash} from "node:crypto";
import test from "node:test";
import {commitV4ScopedProofs} from "../lib/v12-v4-scoped-hold-publication";

const digest = (bytes: Buffer) => createHash("sha256").update(bytes).digest("hex");
const bytes = (s: string) => Buffer.from(s);

function fixture() {
  const files = new Map<string,Buffer>([["proof",bytes("old")],["certificate",bytes("old cert")]]);
  const writes: string[] = [];
  const artifacts = [
    {key:"proof",previousSha256:digest(bytes("old")),value:bytes("new")},
    {key:"time37",previousSha256:null,value:bytes("approved")},
    {key:"certificate",previousSha256:digest(bytes("old cert")),value:bytes("new cert")},
  ];
  const io = {
    read:async (key:string) => files.get(key) ?? null,
    replace:async (key:string,value:Buffer|null) => {writes.push(key); if (value) files.set(key,value); else files.delete(key);},
    journal:async () => {writes.push("journal");},
  };
  return {files,writes,artifacts,io};
}

test("checks signed predecessor hashes and publishes the new certificate last", async () => {
  const {files,writes,artifacts,io} = fixture();
  await commitV4ScopedProofs(artifacts,io,async () => {});
  assert.deepEqual(writes,["journal","proof","time37","certificate"]);
  assert.equal(files.get("certificate")?.toString(),"new cert");
  await assert.rejects(commitV4ScopedProofs(artifacts,io,async () => {}),/PREDECESSOR_MISMATCH/);
  assert.equal(writes.length,4);
});

test("restores original bytes and absence if final readback fails", async () => {
  const {files,writes,artifacts,io} = fixture();
  await assert.rejects(commitV4ScopedProofs(artifacts,io,async () => {throw Error("READBACK_DENIED");}),/READBACK_DENIED/);
  assert.equal(files.get("proof")?.toString(),"old");
  assert.equal(files.get("certificate")?.toString(),"old cert");
  assert.equal(files.has("time37"),false);
  assert.deepEqual(writes,["journal","proof","time37","certificate","certificate","time37","proof"]);
});

test("leaves a foreign replacement intact while rolling back the other artifacts", async () => {
  const {files,writes,artifacts,io} = fixture();
  await assert.rejects(commitV4ScopedProofs(artifacts,io,async () => {
    files.set("proof",bytes("foreign"));
    throw Error("READBACK_DENIED");
  }),/ROLLBACK_CONFLICT/);
  assert.equal(files.get("proof")?.toString(),"foreign");
  assert.equal(files.get("certificate")?.toString(),"old cert");
  assert.equal(files.has("time37"),false);
  assert.deepEqual(writes,["journal","proof","time37","certificate","certificate","time37"]);
});
