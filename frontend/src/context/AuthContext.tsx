"use client";

import React, { createContext, useCallback, useContext, useEffect, useMemo, useState, useSyncExternalStore } from "react";
import { API_BASE, apiFetch, type ApiResult } from "@/lib/api";

export interface UserInfo {
  user_id: number;
  email: string;
  role: string;
  store_id: number | null;
  language: string;
}

interface AuthContextValue {
  token: string | null;
  user: UserInfo | null;
  backendOnline: boolean;
  authError: string | null;
  login: (email: string, password: string) => Promise<boolean>;
  logout: () => void;
  authHeaders: (extra?: Record<string, string>) => Record<string, string>;
  /** Authenticated API call. A 401 (expired or revoked token) signs the user out. */
  api: <T = unknown>(path: string, options?: RequestInit) => Promise<ApiResult<T>>;
  /** Convenience role checks mirroring the backend role groups. */
  can: (group: "ingest" | "alerts" | "admin" | "configure") => boolean;
}

const ROLE_GROUPS: Record<string, string[]> = {
  ingest: ["Admin", "Manager", "ML Engineer"],
  alerts: ["Admin", "Manager", "Floor Staff"],
  configure: ["Admin", "Manager"],
  admin: ["Admin"],
};

const AuthContext = createContext<AuthContextValue | null>(null);

// The session lives in localStorage; React reads it as an external store so the server render
// (no storage) and the first client render agree, and other tabs stay in sync.
const AUTH_EVENT = "rr-auth";

function subscribeAuth(onChange: () => void) {
  window.addEventListener("storage", onChange);
  window.addEventListener(AUTH_EVENT, onChange);
  return () => {
    window.removeEventListener("storage", onChange);
    window.removeEventListener(AUTH_EVENT, onChange);
  };
}

function writeSession(token: string | null, user: UserInfo | null) {
  if (token && user) {
    localStorage.setItem("rr_token", token);
    localStorage.setItem("rr_user", JSON.stringify(user));
  } else {
    localStorage.removeItem("rr_token");
    localStorage.removeItem("rr_user");
  }
  window.dispatchEvent(new Event(AUTH_EVENT));
}

export function AuthProvider({ children }: { children: React.ReactNode }) {
  const token = useSyncExternalStore(subscribeAuth, () => localStorage.getItem("rr_token"), () => null);
  const userRaw = useSyncExternalStore(subscribeAuth, () => localStorage.getItem("rr_user"), () => null);
  const user = useMemo<UserInfo | null>(() => {
    try {
      return userRaw ? (JSON.parse(userRaw) as UserInfo) : null;
    } catch {
      return null;
    }
  }, [userRaw]);
  const [backendOnline, setBackendOnline] = useState<boolean>(true);
  const [authError, setAuthError] = useState<string | null>(null);

  useEffect(() => {
    fetch(`${API_BASE}/health`)
      .then((r) => setBackendOnline(r.ok))
      .catch(() => setBackendOnline(false));
  }, []);

  const login = useCallback(async (email: string, password: string): Promise<boolean> => {
    setAuthError(null);
    try {
      const res = await fetch(`${API_BASE}/auth/login`, {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ email, password }),
      });
      setBackendOnline(true);
      if (!res.ok) {
        const err = await res.json().catch(() => ({}));
        setAuthError(typeof err.detail === "string" ? err.detail : "Invalid credentials");
        return false;
      }
      const data = await res.json();
      writeSession(data.access_token, data.user);
      return true;
    } catch {
      setBackendOnline(false);
      setAuthError("Cannot reach the API server.");
      return false;
    }
  }, []);

  const logout = useCallback(() => writeSession(null, null), []);

  const authHeaders = useCallback(
    (extra?: Record<string, string>) => ({
      ...(token ? { Authorization: `Bearer ${token}` } : {}),
      ...(extra ?? {}),
    }),
    [token]
  );

  const api = useCallback(
    async <T,>(path: string, options: RequestInit = {}): Promise<ApiResult<T>> => {
      const res = await apiFetch<T>(path, options, token);
      if (res.status === 401 && token) logout();
      if (res.status === 0) setBackendOnline(false);
      return res;
    },
    [token, logout]
  );

  const can = useCallback(
    (group: "ingest" | "alerts" | "admin" | "configure") => !!user && ROLE_GROUPS[group].includes(user.role),
    [user]
  );

  return (
    <AuthContext.Provider value={{ token, user, backendOnline, authError, login, logout, authHeaders, api, can }}>
      {children}
    </AuthContext.Provider>
  );
}

export function useAuth() {
  const ctx = useContext(AuthContext);
  if (!ctx) throw new Error("useAuth must be used inside AuthProvider");
  return ctx;
}
