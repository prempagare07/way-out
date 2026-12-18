import { getSignUpUrl } from "@workos-inc/authkit-nextjs";
import { cookies } from "next/headers";
import { redirect } from "next/navigation";
import type { NextRequest } from "next/server";
import { SIGNUP_COOKIE } from "@/lib/roles";

/** /signup?as=resident|driver: remember why they're signing up (for /welcome), then start AuthKit sign-up. */
export async function GET(request: NextRequest) {
  const as = request.nextUrl.searchParams.get("as");
  if (as === "resident" || as === "driver") {
    (await cookies()).set(SIGNUP_COOKIE, as, {
      httpOnly: true,
      sameSite: "lax",
      secure: request.nextUrl.protocol === "https:",
      path: "/",
      maxAge: 30 * 60,
    });
  }
  redirect(await getSignUpUrl());
}
