import { useQueryClient } from "@tanstack/react-query";
import { createContext, useCallback, useContext, useEffect, useMemo, useRef, useState, type ReactNode } from "react";

import { api, clearTokens, currentRefreshToken, installTokens, onSessionInvalidated, publicApi } from "@/api/client";
import type { components } from "@/api/schema";

type Profile = components["schemas"]["UserProfile"];
type TokenPair = components["schemas"]["TokenPair"];

interface AuthState {
  user: Profile | null;
  login(username: string, password: string): Promise<void>;
  logout(): Promise<void>;
}

const AuthContext = createContext<AuthState | null>(null);

export function AuthProvider({ children }: { children: ReactNode }) {
  const [user, setUser] = useState<Profile | null>(null);
  const queryClient = useQueryClient();
  const loginAttempt = useRef(0);

  useEffect(() => onSessionInvalidated(() => {
    setUser(null);
    void queryClient.cancelQueries();
    queryClient.clear();
  }), [queryClient]);

  const login = useCallback(async (username: string, password: string) => {
    const attempt = ++loginAttempt.current;
    const { data: pair } = await publicApi.post<TokenPair>("/auth/login/", { username, password });
    if (attempt !== loginAttempt.current) return;
    await queryClient.cancelQueries();
    if (attempt !== loginAttempt.current) return;
    queryClient.clear();
    installTokens(pair);
    try {
      const { data: profile } = await api.get<Profile>("/auth/me/");
      if (attempt === loginAttempt.current) setUser(profile);
    } catch (error) {
      if (attempt === loginAttempt.current) clearTokens();
      throw error;
    }
  }, [queryClient]);

  const logout = useCallback(async () => {
    loginAttempt.current += 1;
    const refreshToken = currentRefreshToken();
    clearTokens();
    if (refreshToken) await publicApi.post("/auth/logout/", { refresh_token: refreshToken });
  }, []);

  const value = useMemo(() => ({ user, login, logout }), [user, login, logout]);
  return <AuthContext.Provider value={value}>{children}</AuthContext.Provider>;
}

export function useAuth() {
  const auth = useContext(AuthContext);
  if (!auth) throw new Error("AuthProvider is required");
  return auth;
}
