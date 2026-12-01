import test from "node:test";
import assert from "node:assert/strict";
import fs from "node:fs";
import os from "node:os";
import path from "node:path";
import {
  issueOwnerSession,
  verifyOwnerSession,
  OWNER_SESSION_COOKIE,
  USER_SESSION_TTL_MS,
  issueOwnerSessionPersistentUser,
  renewPersistentUserSession,
  revokePersistentUserSession,
  revokeAllPersistentUserSessions,
  ownerSessionCookieOptions,
} from "../lib/server/owner-session";

const key=Buffer.alloc(32,7).toString("base64url");

test("signed owner session binds purpose audience nonce and expiry",()=>{
  const now=1_800_000_000_000;
  const token=issueOwnerSession({
    key,subject:"user-1",purpose:"ADMIN",audience:"professional-dismanager.net",
    now,ttlMs:60_000,
  });
  const value=verifyOwnerSession(token,{key,purpose:"ADMIN",audience:"professional-dismanager.net",now:now+1});
  assert.equal(value.subject,"user-1");
  assert.match(value.nonce,/^[A-Za-z0-9_-]{20,}$/);
  assert.throws(()=>verifyOwnerSession(token,{key,purpose:"USER",audience:"professional-dismanager.net",now:now+1}));
  assert.throws(()=>verifyOwnerSession(token,{key,purpose:"ADMIN",audience:"wrong.example",now:now+1}));
  assert.throws(()=>verifyOwnerSession(token,{key,purpose:"ADMIN",audience:"professional-dismanager.net",now:now+60_001}));
  assert.equal(OWNER_SESSION_COOKIE,"disdex_owner_session");
});

test("legacy fixed cookies are not valid session tokens",()=>{
  for(const token of ["1","active","disdex_auth=1","disdex_admin_session=active",""]){
    assert.throws(()=>verifyOwnerSession(token,{key,purpose:"ADMIN",audience:"professional-dismanager.net",now:1_800_000_000_000}));
  }
});


test("persistent USER login survives old timeout, renews, and revokes all signed copies", () => {
  const dir = fs.mkdtempSync(path.join(os.tmpdir(), "disdex-user-session-"));
  const previous = process.env.DISDEX_USER_SESSION_DIR;
  process.env.DISDEX_USER_SESSION_DIR = dir;
  try {
    const now = Date.now();
    const audience = "professional-dismanager.net";
    const input = { key, subject: "user-1", audience, now };
    const token = issueOwnerSessionPersistentUser(input);
    const verify = (value: string, at: number) => verifyOwnerSession(value, { key, audience, purpose: "USER", now: at });
    const original = verify(token, now + 10 * 60 * 1000 + 1);
    assert.equal(original.persistent, true);
    assert.equal(original.expiresAt, now + USER_SESSION_TTL_MS);
    assert.equal(renewPersistentUserSession(token, { key, audience, now: now + 60_000 }), null);
    const renewalTime = now + USER_SESSION_TTL_MS - 60_000;
    const renewed = renewPersistentUserSession(token, { key, audience, now: renewalTime });
    assert.ok(renewed);
    const next = verify(renewed!, renewalTime);
    assert.equal(next.nonce, original.nonce);
    assert.equal(next.expiresAt, renewalTime + USER_SESSION_TTL_MS);
    assert.throws(() => verify(token, original.expiresAt));
    assert.throws(() => verifyOwnerSession(token, { key, audience, purpose: "ADMIN", now }));
    assert.throws(() => verifyOwnerSession(token, { key, audience: "other.example", purpose: "USER", now }));
    assert.throws(() => issueOwnerSession({ ...input, purpose: "ADMIN", ttlMs: USER_SESSION_TTL_MS }));
    assert.equal(ownerSessionCookieOptions(USER_SESSION_TTL_MS / 1000).httpOnly, true);
    assert.equal(ownerSessionCookieOptions(USER_SESSION_TTL_MS / 1000).secure, true);
    // Revoking the original also invalidates a concurrently minted token sharing its nonce.
    revokePersistentUserSession(token, { key, audience });
    assert.throws(() => verify(token, now + 1));
    assert.throws(() => verify(renewed!, renewalTime + 1));
    assert.throws(() => renewPersistentUserSession(token, { key, audience, now: renewalTime }));
    const another = issueOwnerSessionPersistentUser(input);
    const unrelated = issueOwnerSessionPersistentUser({ ...input, subject: "user-2" });
    revokeAllPersistentUserSessions("user-1");
    assert.throws(() => verify(another, now + 1));
    assert.equal(verify(unrelated, now + 1).subject, "user-2");
  } finally {
    if (previous === undefined) delete process.env.DISDEX_USER_SESSION_DIR;
    else process.env.DISDEX_USER_SESSION_DIR = previous;
    fs.rmSync(dir, { recursive: true, force: true });
  }
});
