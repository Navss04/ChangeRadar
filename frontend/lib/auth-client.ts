/**
 * Lightweight auth client that wraps our custom FastAPI JWT auth endpoints.
 * This is NOT using Better Auth's server adapter — our backend is FastAPI,
 * so we call our own /auth/* REST endpoints and manage tokens in localStorage.
 */

import { getApiBaseUrl } from "./api-config";

export interface AuthUser {
  id: string;
  username: string;
  email: string | null;
  tier: "guest" | "registered";
  storage_used_bytes: number;
  storage_quota_bytes: number;
  email_verified: boolean;
}

export interface AuthTokens {
  access_token: string;
  refresh_token: string;
  user_id: string;
  username: string;
  tier: string;
}

// ---------------------------------------------------------------------------
// Token storage (localStorage — SSR safe)
// ---------------------------------------------------------------------------

const KEYS = {
  access: "cp_access_token",
  refresh: "cp_refresh_token",
  user: "cp_user",
} as const;

export function getAccessToken(): string | null {
  if (typeof window === "undefined") return null;
  return localStorage.getItem(KEYS.access);
}

export function getStoredUser(): AuthUser | null {
  if (typeof window === "undefined") return null;
  try {
    const raw = localStorage.getItem(KEYS.user);
    return raw ? JSON.parse(raw) : null;
  } catch {
    return null;
  }
}

function storeTokens(tokens: AuthTokens): void {
  localStorage.setItem(KEYS.access, tokens.access_token);
  localStorage.setItem(KEYS.refresh, tokens.refresh_token);
  // Set lightweight cookie for middleware auth-gating (no sensitive data)
  document.cookie = "cp_authed=1; path=/; SameSite=Lax; Max-Age=2592000";
}

function clearTokens(): void {
  if (typeof window !== "undefined") {
    localStorage.removeItem(KEYS.access);
    localStorage.removeItem(KEYS.refresh);
    localStorage.removeItem(KEYS.user);
    localStorage.removeItem("changepilot_github_token");
    localStorage.removeItem("github_token");
    localStorage.removeItem("cp_recent_folders");
    // Clear all user-scoped github tokens
    Object.keys(localStorage).forEach((k) => {
      if (k.startsWith("cp_gh_token_")) {
        localStorage.removeItem(k);
      }
    });
  }
  // Clear middleware cookie
  document.cookie = "cp_authed=; path=/; Max-Age=0";
}

export function getUserGithubToken(userId?: string): string | null {
  if (typeof window === "undefined") return null;
  const u = userId || getStoredUser()?.id;
  if (!u) return null;
  // Ephemeral session storage takes precedence to avoid permanent disk persistence
  try {
    return sessionStorage.getItem(`cp_gh_token_${u}`) || localStorage.getItem(`cp_gh_token_${u}`);
  } catch {
    return null;
  }
}

export function setUserGithubToken(token: string, userId?: string): void {
  if (typeof window === "undefined") return;
  const u = userId || getStoredUser()?.id;
  if (u) {
    try {
      sessionStorage.setItem(`cp_gh_token_${u}`, token);
      // Remove from permanent disk localStorage
      localStorage.removeItem(`cp_gh_token_${u}`);
    } catch {
      // In restricted webviews, fallback silently
    }
  }
}

export function removeUserGithubToken(userId?: string): void {
  if (typeof window === "undefined") return;
  const u = userId || getStoredUser()?.id;
  try {
    if (u) {
      sessionStorage.removeItem(`cp_gh_token_${u}`);
      localStorage.removeItem(`cp_gh_token_${u}`);
    }
    sessionStorage.removeItem("changepilot_github_token");
    sessionStorage.removeItem("github_token");
    localStorage.removeItem("changepilot_github_token");
    localStorage.removeItem("github_token");
  } catch {
    // Ignore storage clear errors
  }
}

function storeUser(user: AuthUser): void {
  localStorage.setItem(KEYS.user, JSON.stringify(user));
}

// ---------------------------------------------------------------------------
// API helpers
// ---------------------------------------------------------------------------

async function authFetch(path: string, init?: RequestInit): Promise<Response> {
  return fetch(`${getApiBaseUrl()}/auth${path}`, {
    headers: { "Content-Type": "application/json" },
    ...init,
  });
}

async function authFetchAuthed(path: string, init?: RequestInit): Promise<Response> {
  const token = getAccessToken();
  return fetch(`${getApiBaseUrl()}/auth${path}`, {
    headers: {
      "Content-Type": "application/json",
      ...(token ? { Authorization: `Bearer ${token}` } : {}),
    },
    ...init,
  });
}

// ---------------------------------------------------------------------------
// Auth actions
// ---------------------------------------------------------------------------

export async function signUp(
  username: string,
  password: string,
  email?: string
): Promise<AuthUser> {
  clearTokens();
  const res = await authFetch("/register", {
    method: "POST",
    body: JSON.stringify({ username, password, email: email || null }),
  });
  if (!res.ok) {
    const err = await res.json().catch(() => ({ detail: "Registration failed" }));
    throw new Error(err.detail || "Registration failed");
  }
  const tokens: AuthTokens = await res.json();
  storeTokens(tokens);
  return fetchMe();
}

export async function signIn(usernameOrEmail: string, password: string): Promise<AuthUser> {
  clearTokens();
  const res = await authFetch("/login", {
    method: "POST",
    body: JSON.stringify({ username: usernameOrEmail, password }),
  });
  if (!res.ok) {
    const err = await res.json().catch(() => ({ detail: "Login failed" }));
    throw new Error(err.detail || "Invalid credentials");
  }
  const tokens: AuthTokens = await res.json();
  storeTokens(tokens);
  return fetchMe();
}

export async function signInAsGuest(): Promise<AuthUser> {
  clearTokens();
  const res = await authFetch("/guest", { method: "POST" });
  if (!res.ok) throw new Error("Failed to create guest session");
  const tokens: AuthTokens = await res.json();
  storeTokens(tokens);
  return fetchMe();
}

export async function signOut(): Promise<void> {
  try {
    await authFetchAuthed("/logout", { method: "POST" });
  } catch {
    // Best-effort — clear local state regardless
  } finally {
    clearTokens();
  }
}

export async function fetchMe(): Promise<AuthUser> {
  const res = await authFetchAuthed("/me");
  if (!res.ok) throw new Error("Not authenticated");
  const user: AuthUser = await res.json();
  storeUser(user);
  return user;
}

export async function refreshAccessToken(): Promise<string | null> {
  if (typeof window === "undefined") return null;
  const refresh = localStorage.getItem(KEYS.refresh);
  if (!refresh) return null;
  const res = await authFetch("/refresh", {
    method: "POST",
    body: JSON.stringify({ refresh_token: refresh }),
  });
  if (!res.ok) {
    clearTokens();
    return null;
  }
  const tokens: AuthTokens = await res.json();
  storeTokens(tokens);
  return tokens.access_token;
}

/** Build an Authorization header object for use with the API. */
export function authHeader(): Record<string, string> {
  const token = getAccessToken();
  return token ? { Authorization: `Bearer ${token}` } : {};
}

/** Check whether the user is currently authenticated (has an access token). */
export function isAuthenticated(): boolean {
  return Boolean(getAccessToken());
}

/** Check backend config (e.g. is_cloud). */
export async function getAuthConfig(): Promise<{ is_cloud: boolean }> {
  const res = await fetch(`${getApiBaseUrl()}/auth/config`);
  if (!res.ok) return { is_cloud: false };
  return res.json();
}
