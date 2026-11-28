import { createContext, useCallback, useContext, useEffect, useState, type ReactNode } from "react";
import { api, refreshSession, setAccessToken } from "./api";

export type Role = "ADMIN" | "FACULTY" | "STUDENT";
export type User = {
  id: string;
  email: string;
  full_name: string;
  role: Role;
  batch: string | null;
  faculty_id: string | null;
  institution: { id: string; name: string; code: string; timezone: string } | null;
};

type AuthState = {
  user: User | null;
  loading: boolean;
  login: (email: string, password: string) => Promise<void>;
  register: (body: { code: string; email: string; full_name: string; password: string }) => Promise<void>;
  logout: () => Promise<void>;
  changePassword: (current_password: string, new_password: string) => Promise<void>;
};

const AuthContext = createContext<AuthState | null>(null);

export function AuthProvider({ children }: { children: ReactNode }) {
  const [user, setUser] = useState<User | null>(null);
  const [loading, setLoading] = useState(true);

  useEffect(() => {
    refreshSession()
      .then(async (ok) => (ok ? setUser(await api<User>("/auth/me/")) : null))
      .finally(() => setLoading(false));
  }, []);

  const accept = useCallback((data: { access: string; user: User }) => {
    setAccessToken(data.access);
    setUser(data.user);
  }, []);

  const value: AuthState = {
    user,
    loading,
    login: async (email, password) => accept(await api("/auth/login/", { method: "POST", json: { email, password } }, false)),
    register: async (body) => accept(await api("/auth/register/", { method: "POST", json: body }, false)),
    changePassword: async (current_password, new_password) =>
      accept(await api("/auth/change-password/", { method: "POST", json: { current_password, new_password } })),
    logout: async () => {
      await api("/auth/logout/", { method: "POST" }, false).catch(() => null);
      setAccessToken(null);
      setUser(null);
    },
  };
  return <AuthContext.Provider value={value}>{children}</AuthContext.Provider>;
}

export function useAuth() {
  const ctx = useContext(AuthContext);
  if (!ctx) throw new Error("useAuth outside AuthProvider");
  return ctx;
}
