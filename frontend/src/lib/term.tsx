import { useQuery } from "@tanstack/react-query";
import { createContext, useContext, useEffect, useState, type ReactNode } from "react";
import { api, type Page } from "./api";

export type Term = { id: string; name: string; start_date: string; end_date: string; is_current: boolean };
type Ctx = { terms: Term[]; term: Term | undefined; setTermId: (id: string) => void; loading: boolean };
const TermContext = createContext<Ctx | null>(null);

export function TermProvider({ children }: { children: ReactNode }) {
  const q = useQuery({ queryKey: ["/terms/"], queryFn: () => api<Page<Term>>("/terms/?page_size=200") });
  const [termId, setTermId] = useState<string | null>(() => {
    try {
      return localStorage.getItem("tt-term");
    } catch {
      return null;
    }
  });
  const terms = q.data?.results ?? [];
  const term = terms.find((t) => t.id === termId) ?? terms.find((t) => t.is_current) ?? terms[0];
  useEffect(() => {
    try {
      if (termId) localStorage.setItem("tt-term", termId);
    } catch {
      /* ignore */
    }
  }, [termId]);
  return <TermContext.Provider value={{ terms, term, setTermId, loading: q.isLoading }}>{children}</TermContext.Provider>;
}

export function useTerm() {
  const ctx = useContext(TermContext);
  if (!ctx) throw new Error("useTerm outside TermProvider");
  return ctx;
}

export function useList<T = Record<string, unknown>>(path: string, params: Record<string, string | undefined> = {}, enabled = true) {
  const qs = new URLSearchParams({ page_size: "1000" });
  for (const [k, v] of Object.entries(params)) if (v) qs.set(k, v);
  return useQuery({ queryKey: [path, params], enabled, queryFn: () => api<Page<T>>(`${path}?${qs}`).then((p) => p.results) });
}
