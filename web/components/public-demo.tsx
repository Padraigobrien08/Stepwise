"use client";

import { createContext, useCallback, useContext, useEffect, useState } from "react";

/** GET /demo/status: what this visitor has left in the public demo. */
export type DemoStatus = {
  questions_left: number;
  per_hour: number;
  per_day: number;
  budget_available: boolean;
};

/**
 * "demo": the API runs as a public demo (read-only, limited questions).
 * "full": it doesn't. "unknown": not answered yet, or the API is unreachable.
 * Controls that change data show only in "full", so they stay hidden until
 * the API has said they'll work.
 */
export type DemoMode = "unknown" | "demo" | "full";

type PublicDemo = { mode: DemoMode; status: DemoStatus | null; refresh: () => void };

const PublicDemoContext = createContext<PublicDemo>({
  mode: "unknown",
  status: null,
  refresh: () => {},
});

export function PublicDemoProvider({ children }: { children: React.ReactNode }) {
  const [mode, setMode] = useState<DemoMode>("unknown");
  const [status, setStatus] = useState<DemoStatus | null>(null);

  const refresh = useCallback(() => {
    fetch("/api/demo/status", { cache: "no-store" })
      .then(async r => {
        if (r.ok) {
          setStatus(await r.json());
          setMode("demo");
        } else if (r.status === 404) {
          setMode("full");
        }
      })
      .catch(() => {});
  }, []);

  useEffect(refresh, [refresh]);

  return (
    <PublicDemoContext.Provider value={{ mode, status, refresh }}>
      {children}
    </PublicDemoContext.Provider>
  );
}

export function usePublicDemo(): PublicDemo {
  return useContext(PublicDemoContext);
}
