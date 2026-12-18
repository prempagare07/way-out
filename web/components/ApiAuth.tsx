"use client";

import { useAccessToken, useAuth } from "@workos-inc/authkit-nextjs/components";
import { useEffect } from "react";
import { setTokenSource } from "@/lib/api";

const signedOut = async () => undefined;

/** Hands the session's access token to lib/api (and so to /live). Renders nothing. */
export function ApiAuth() {
  const { user, loading } = useAuth();
  const { getAccessToken, refresh } = useAccessToken();
  useEffect(() => {
    if (loading) return;
    if (user) setTokenSource(getAccessToken, refresh);
    else setTokenSource(signedOut);
  }, [loading, user, getAccessToken, refresh]);
  return null;
}
