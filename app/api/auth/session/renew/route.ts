import { NextRequest, NextResponse } from "next/server";
import {
  loadOwnerSessionKey, OWNER_SESSION_COOKIE, ownerSessionCookieOptions,
  renewPersistentUserSession, USER_SESSION_TTL_MS, verifyOwnerSession,
} from "@/lib/server/owner-session";
import { findUserById } from "@/lib/server/user-db";
import { requireSameOriginMutation } from "@/lib/server/request-security";

export const runtime = "nodejs";
export const dynamic = "force-dynamic";
const headers = { "Cache-Control": "private, no-store, max-age=0" };

export async function POST(request: NextRequest) {
  try { requireSameOriginMutation(request); }
  catch { return NextResponse.json({ ok: false }, { status: 403, headers }); }
  const token = request.cookies.get(OWNER_SESSION_COOKIE)?.value || "";
  const audience = request.headers.get("x-forwarded-host") || request.headers.get("host") || request.nextUrl.host;
  const key = loadOwnerSessionKey();
  try {
    const payload = verifyOwnerSession(token, { key, audience, purpose: "USER" });
    if (!payload.persistent) return new NextResponse(null, { status: 204, headers });
    const user = await findUserById(payload.subject);
    if (!user?.isApproved) return NextResponse.json({ ok: false }, { status: 401, headers });
    const renewed = renewPersistentUserSession(token, { key, audience });
    const response = new NextResponse(null, { status: 204, headers });
    if (renewed) response.cookies.set(OWNER_SESSION_COOKIE, renewed, ownerSessionCookieOptions(USER_SESSION_TTL_MS / 1000));
    return response;
  } catch {
    return NextResponse.json({ ok: false }, { status: 401, headers });
  }
}
