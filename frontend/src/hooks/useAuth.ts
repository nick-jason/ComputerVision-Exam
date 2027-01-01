import { useEffect, useState } from "react";
import { fetchQuickLoginEnabled, me } from "../api";
import type { User } from "../types";

/** The signed-in user (restored from the session cookie) and the quick-login setting. */
export function useAuth() {
  const [user, setUser] = useState<User | null>(null);
  const [authChecked, setAuthChecked] = useState(false);
  const [quickEnabled, setQuickEnabled] = useState<boolean | null>(null);

  useEffect(() => {
    let cancelled = false;
    me()
      .then((current) => {
        if (!cancelled) setUser(current);
      })
      .catch(() => undefined)
      .finally(() => {
        if (!cancelled) setAuthChecked(true);
      });
    fetchQuickLoginEnabled()
      .then((enabled) => {
        if (!cancelled) setQuickEnabled(enabled);
      })
      .catch(() => {
        if (!cancelled) setQuickEnabled(false);
      });
    return () => {
      cancelled = true;
    };
  }, []);

  return { user, setUser, authChecked, quickEnabled };
}
