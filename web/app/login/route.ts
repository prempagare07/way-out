import { getSignInUrl } from "@workos-inc/authkit-nextjs";
import { redirect } from "next/navigation";

/** Starts AuthKit sign-in. Also the dashboard's Initiate login URI (bookmarks, password resets, invites). */
export async function GET() {
  redirect(await getSignInUrl());
}
