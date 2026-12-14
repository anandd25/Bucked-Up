import { createClient } from "@supabase/supabase-js";

const url = import.meta.env.VITE_SUPABASE_URL;
const key = import.meta.env.VITE_SUPABASE_ANON_KEY;

/** False when the Supabase env vars are missing: the app then uses the backend's dev login (AUTH_MODE=dev). */
export const supabaseEnabled = Boolean(url && key);

// Only the public anon key belongs in the browser. Never put the service-role key here.
export const supabase = supabaseEnabled ? createClient(url, key) : null;
