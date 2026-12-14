import { useCallback, useEffect, useState } from "react";
import { setTokenProvider } from "./api.js";
import { supabase, supabaseEnabled } from "./supabase.js";

const DEV_KEY = "bucked-up-dev-session";
const nameOf = (email) => (email || "").split("@")[0];
const devId = (email) => (email.toLowerCase().replace(/[^a-z0-9_-]/g, "_").slice(0, 64).padEnd(3, "_"));

function fromSupabase(user) {
  if (!user) return null;
  return { userId: user.id, email: user.email, name: user.user_metadata?.name || nameOf(user.email) };
}

function readDev() {
  try {
    return JSON.parse(localStorage.getItem(DEV_KEY));
  } catch {
    return null;
  }
}

/**
 * Sign-in state. With Supabase env vars set it uses Supabase Auth (the backend verifies the same token).
 * Without them it falls back to the backend's dev login (needs AUTH_MODE=dev on the server, local use only).
 */
export function useSession() {
  const [session, setSession] = useState(null);
  const [loading, setLoading] = useState(true);

  useEffect(() => {
    if (!supabaseEnabled) {
      const dev = readDev();
      setSession(dev);
      setTokenProvider(async () => (readDev() ? `dev:${readDev().userId}` : null));
      setLoading(false);
      return undefined;
    }
    setTokenProvider(async () => (await supabase.auth.getSession()).data.session?.access_token ?? null);
    supabase.auth.getSession().then(({ data }) => {
      setSession(fromSupabase(data.session?.user));
      setLoading(false);
    });
    const { data: sub } = supabase.auth.onAuthStateChange((_event, s) => setSession(fromSupabase(s?.user)));
    return () => sub.subscription.unsubscribe();
  }, []);

  const signIn = useCallback(async ({ email, password }) => {
    if (!supabaseEnabled) {
      const s = { userId: devId(email), email, name: nameOf(email) };
      localStorage.setItem(DEV_KEY, JSON.stringify(s));
      return setSession(s);
    }
    const { error } = await supabase.auth.signInWithPassword({ email, password });
    if (error) throw new Error(error.message);
    return undefined;
  }, []);

  /** Returns { needsConfirm: true } when Supabase requires the email to be confirmed before the first sign-in. */
  const signUp = useCallback(async ({ name, email, password }) => {
    if (!supabaseEnabled) {
      const s = { userId: devId(email), email, name: name || nameOf(email) };
      localStorage.setItem(DEV_KEY, JSON.stringify(s));
      setSession(s);
      return {};
    }
    const { data, error } = await supabase.auth.signUp({ email, password, options: { data: { name } } });
    if (error) throw new Error(error.message);
    return { needsConfirm: !data.session };
  }, []);

  const signOut = useCallback(async () => {
    if (!supabaseEnabled) {
      localStorage.removeItem(DEV_KEY);
      return setSession(null);
    }
    await supabase.auth.signOut();
    return undefined;
  }, []);

  return { session, loading, signIn, signUp, signOut, devMode: !supabaseEnabled };
}
