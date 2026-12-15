"use server";

import { signOut } from "@workos-inc/authkit-nextjs";

/** POST only (a server action): a GET sign-out could be triggered by a prefetch or an <img>. */
export async function signOutAction() {
  await signOut();
}
