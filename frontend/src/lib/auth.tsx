import { createContext, useCallback, useContext, useEffect, useMemo, useState } from "react";
import type { ReactNode } from "react";
import { api, clearAccessToken, setAccessToken } from "./api";
import type { AuthUser } from "../types";

interface AuthContextValue {
  user: AuthUser | null;
  loading: boolean;
  login: (email: string, password: string) => Promise<void>;
  bootstrap: (
    email: string,
    password: string,
    name: string,
    bootstrapToken?: string
  ) => Promise<void>;
  logout: () => Promise<void>;
  hasPermission: (permission: string) => boolean;
}

const AuthContext = createContext<AuthContextValue | null>(null);

function grantsPermission(grants: string[], permission: string) {
  if (grants.includes("*") || grants.includes(permission)) return true;
  const prefix = permission.split(".", 1)[0];
  return grants.includes(`${prefix}.*`);
}

export function AuthProvider({ children }: { children: ReactNode }) {
  const [user, setUser] = useState<AuthUser | null>(null);
  const [loading, setLoading] = useState(true);

  useEffect(() => {
    let cancelled = false;
    api
      .me()
      .then((currentUser) => {
        if (!cancelled) setUser(currentUser);
      })
      .catch(() => {
        clearAccessToken();
        if (!cancelled) setUser(null);
      })
      .finally(() => {
        if (!cancelled) setLoading(false);
      });
    return () => {
      cancelled = true;
    };
  }, []);

  const login = useCallback(async (email: string, password: string) => {
    const res = await api.login({ email, password });
    setAccessToken(res.access_token);
    setUser(res.user);
  }, []);

  const bootstrap = useCallback(
    async (email: string, password: string, name: string, bootstrapToken?: string) => {
      const res = await api.bootstrap({
        email,
        password,
        name,
        bootstrap_token: bootstrapToken || null,
      });
      setAccessToken(res.access_token);
      setUser(res.user);
    },
    []
  );

  const logout = useCallback(async () => {
    await api.logout().catch(() => undefined);
    clearAccessToken();
    setUser(null);
  }, []);

  const hasPermission = useCallback(
    (permission: string) => (user ? grantsPermission(user.permissions, permission) : false),
    [user]
  );

  const value = useMemo(
    () => ({ user, loading, login, bootstrap, logout, hasPermission }),
    [bootstrap, hasPermission, loading, login, logout, user]
  );

  return <AuthContext.Provider value={value}>{children}</AuthContext.Provider>;
}

export function useAuth() {
  const ctx = useContext(AuthContext);
  if (!ctx) throw new Error("useAuth deve ser usado dentro de AuthProvider");
  return ctx;
}

/** Como `useAuth`, mas devolve `null` fora do provider (HUD isolado, testes). */
export function useOptionalAuth() {
  return useContext(AuthContext);
}
