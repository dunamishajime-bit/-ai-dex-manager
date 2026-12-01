import { NextRequest, NextResponse } from "next/server";
import { OWNER_SESSION_COOKIE, loadOwnerSessionKey, revokePersistentUserSession } from "@/lib/server/owner-session";
import { requireSameOriginMutation } from "@/lib/server/request-security";

export async function POST(request: NextRequest) {
  try {
    requireSameOriginMutation(request);
  } catch {
    return NextResponse.json({ success: false, error: "origin mismatch" }, { status: 403 });
  }
  try {
    revokePersistentUserSession(request.cookies.get(OWNER_SESSION_COOKIE)?.value || "", {
      key: loadOwnerSessionKey(),
      audience: request.headers.get("x-forwarded-host") || request.headers.get("host") || request.nextUrl.host,
    });
  } catch {
    return NextResponse.json({ success: false, error: "session revocation failed" }, { status: 503 });
  }
  const response = NextResponse.json({ success: true });
  response.cookies.delete(OWNER_SESSION_COOKIE);
  response.cookies.delete("disdex_admin_otp_challenge");
  response.cookies.delete("disdex_admin_deploy_otp_challenge");
  response.cookies.delete("disdex_production_otp_challenge");
  return response;
}
