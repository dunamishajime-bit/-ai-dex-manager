import crypto from "node:crypto";
import fs from "node:fs";
import path from "node:path";
import type { NextRequest } from "next/server";

export const OWNER_SESSION_COOKIE = "disdex_owner_session";
export const USER_SESSION_TTL_MS = 30 * 24 * 60 * 60 * 1000;
const SHORT_SESSION_MAX_MS = 12 * 60 * 60 * 1000;
const USER_SESSION_RENEW_WINDOW_MS = 7 * 24 * 60 * 60 * 1000;
export type OwnerSessionPurpose = "USER" | "ADMIN";

export type OwnerSessionPayload = {
  schema: "disdex-owner-session/v1";
  subject: string;
  purpose: OwnerSessionPurpose;
  audience: string;
  nonce: string;
  issuedAt: number;
  expiresAt: number;
  persistent?: true;
};

function decodeKey(value: string) {
  if (!value) throw new Error("OWNER_SESSION_HMAC_KEY_MISSING");
  let key: Buffer;
  try { key = Buffer.from(value, "base64url"); } catch { throw new Error("OWNER_SESSION_HMAC_KEY_INVALID"); }
  if (key.length < 32) throw new Error("OWNER_SESSION_HMAC_KEY_TOO_SHORT");
  return key;
}

export function loadOwnerSessionKey() {
  return process.env.DISDEX_OWNER_SESSION_HMAC_KEY?.trim() || "";
}

function encode(value: unknown) {
  return Buffer.from(JSON.stringify(value), "utf8").toString("base64url");
}

function sign(input: string, key: string) {
  return crypto.createHmac("sha256", decodeKey(key)).update(input).digest("base64url");
}

function safeTextEqual(a: string, b: string) {
  const left = Buffer.from(a);
  const right = Buffer.from(b);
  return left.length === right.length && crypto.timingSafeEqual(left, right);
}

export function issueOwnerSession(input: {
  key: string;
  subject: string;
  purpose: OwnerSessionPurpose;
  audience: string;
  now?: number;
  ttlMs: number;
}) {
  const now = input.now ?? Date.now();
  if (!input.subject || !input.audience || !Number.isFinite(input.ttlMs) || input.ttlMs <= 0 || input.ttlMs > SHORT_SESSION_MAX_MS) {
    throw new Error("OWNER_SESSION_INPUT_INVALID");
  }
  const payload: OwnerSessionPayload = {
    schema: "disdex-owner-session/v1",
    subject: input.subject,
    purpose: input.purpose,
    audience: input.audience,
    nonce: crypto.randomBytes(18).toString("base64url"),
    issuedAt: now,
    expiresAt: now + input.ttlMs,
  };
  return signPayload(payload, input.key);
}

function signPayload(payload: OwnerSessionPayload, key: string) {
  const signed = "v1." + encode(payload);
  return signed + "." + sign(signed, key);
}

function userSessionDirectory() {
  const sharedStore = process.env.DISDEX_DEPLOY_APPROVAL_STORE_PATH;
  return process.env.DISDEX_USER_SESSION_DIR || path.join(
    sharedStore ? path.dirname(sharedStore) : path.join(process.cwd(), "data"),
    "user-sessions",
  );
}

function persistentSessionPath(nonce: string) {
  if (!/^[A-Za-z0-9_-]{24}$/.test(nonce)) throw new Error("USER_SESSION_NONCE_INVALID");
  return path.join(userSessionDirectory(), nonce + ".json");
}

function assertPersistentSession(payload: OwnerSessionPayload) {
  const raw = fs.readFileSync(persistentSessionPath(payload.nonce), "utf8");
  const record = JSON.parse(raw);
  if (record.subject !== payload.subject || record.audience !== payload.audience) {
    throw new Error("USER_SESSION_REVOKED");
  }
}

// This helper is only called after the server consumes a successful USER_LOGIN factor.
export function issueOwnerSessionPersistentUser(input: {
  key: string; subject: string; audience: string; now?: number;
}) {
  const now = input.now ?? Date.now();
  if (!input.subject || !input.audience || !Number.isFinite(now)) throw new Error("USER_SESSION_INPUT_INVALID");
  const payload: OwnerSessionPayload = {
    schema: "disdex-owner-session/v1", subject: input.subject, purpose: "USER",
    audience: input.audience, nonce: crypto.randomBytes(18).toString("base64url"),
    issuedAt: now, expiresAt: now + USER_SESSION_TTL_MS, persistent: true,
  };
  const token = signPayload(payload, input.key);
  fs.mkdirSync(userSessionDirectory(), { recursive: true, mode: 0o700 });
  fs.writeFileSync(persistentSessionPath(payload.nonce), JSON.stringify({
    subject: payload.subject, audience: payload.audience,
  }), { mode: 0o600, flag: "wx" });
  return token;
}

export function renewPersistentUserSession(token: string, input: {
  key: string; audience: string; now?: number;
}) {
  const now = input.now ?? Date.now();
  const payload = verifyOwnerSession(token, { ...input, purpose: "USER", now });
  if (!payload.persistent || payload.expiresAt - now > USER_SESSION_RENEW_WINDOW_MS) return null;
  // Retain the same nonce: logout invalidates every renewed token, including a racing response.
  return signPayload({ ...payload, issuedAt: now, expiresAt: now + USER_SESSION_TTL_MS }, input.key);
}

export function revokePersistentUserSession(token: string, input: { key: string; audience: string }) {
  let payload: OwnerSessionPayload;
  try { payload = verifyOwnerSessionClaims(token, { ...input, purpose: "USER" }); }
  catch { return; }
  if (payload.persistent) {
    try { fs.unlinkSync(persistentSessionPath(payload.nonce)); }
    catch (error) { if ((error as NodeJS.ErrnoException).code !== "ENOENT") throw error; }
  }
}

// Credential resets and account deletion invalidate all remembered sessions for that user.
export function revokeAllPersistentUserSessions(subject: string) {
  let files: string[];
  try { files = fs.readdirSync(userSessionDirectory()); }
  catch (error) {
    if ((error as NodeJS.ErrnoException).code === "ENOENT") return;
    throw error;
  }
  for (const name of files) {
    if (!/^[A-Za-z0-9_-]{24}\.json$/.test(name)) continue;
    const file = path.join(userSessionDirectory(), name);
    try {
      const record = JSON.parse(fs.readFileSync(file, "utf8"));
      if (record.subject === subject) fs.unlinkSync(file);
    } catch (error) {
      if ((error as NodeJS.ErrnoException).code !== "ENOENT") throw error;
    }
  }
}

function verifyOwnerSessionClaims(token: string, input: {
  key: string;
  purpose: OwnerSessionPurpose;
  audience: string;
  now?: number;
}) {
  if (!token || typeof token !== "string") throw new Error("OWNER_SESSION_MISSING");
  const parts = token.split(".");
  if (parts.length !== 3 || parts[0] !== "v1") throw new Error("OWNER_SESSION_FORMAT_INVALID");
  const signed = parts[0] + "." + parts[1];
  const expected = sign(signed, input.key);
  if (!safeTextEqual(expected, parts[2])) throw new Error("OWNER_SESSION_SIGNATURE_INVALID");
  let payload: OwnerSessionPayload;
  try { payload = JSON.parse(Buffer.from(parts[1], "base64url").toString("utf8")); }
  catch { throw new Error("OWNER_SESSION_PAYLOAD_INVALID"); }
  const now = input.now ?? Date.now();
  if (payload.schema !== "disdex-owner-session/v1"
      || !payload.subject || payload.purpose !== input.purpose || payload.audience !== input.audience
      || !/^[A-Za-z0-9_-]{20,}$/.test(payload.nonce)
      || !Number.isFinite(payload.issuedAt) || !Number.isFinite(payload.expiresAt)
      || payload.issuedAt > now + 10_000 || payload.expiresAt <= now || payload.expiresAt <= payload.issuedAt
      || (payload.persistent !== undefined && (payload.persistent !== true || payload.purpose !== "USER"))
      || payload.expiresAt - payload.issuedAt > (payload.persistent ? USER_SESSION_TTL_MS : SHORT_SESSION_MAX_MS)) {
    throw new Error("OWNER_SESSION_CLAIMS_INVALID");
  }
  return payload;
}

export function verifyOwnerSession(token: string, input: {
  key: string; purpose: OwnerSessionPurpose; audience: string; now?: number;
}) {
  const payload = verifyOwnerSessionClaims(token, input);
  if (payload.persistent) assertPersistentSession(payload);
  return payload;
}

export function verifyRequestSession(request: NextRequest, purposes: OwnerSessionPurpose[]) {
  const token = request.cookies.get(OWNER_SESSION_COOKIE)?.value || "";
  const audience = request.headers.get("x-forwarded-host") || request.headers.get("host") || request.nextUrl.host;
  const key = loadOwnerSessionKey();
  let last: unknown;
  for (const purpose of purposes) {
    try { return verifyOwnerSession(token, { key, purpose, audience }); }
    catch (error) { last = error; }
  }
  throw last instanceof Error ? last : new Error("OWNER_SESSION_INVALID");
}

export function ownerSessionCookieOptions(maxAgeSeconds: number) {
  return { httpOnly: true, secure: true, sameSite: "strict" as const, path: "/", maxAge: maxAgeSeconds };
}
