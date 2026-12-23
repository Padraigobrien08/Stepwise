"use client";

import Link from "next/link";
import { AlertTriangle, Plus, Rss } from "lucide-react";
import { usePublicDemo } from "@/components/public-demo";

const LINK = "flex items-center gap-1.5 h-9 px-3 rounded-lg border border-border bg-card text-sm font-medium text-muted-foreground hover:text-foreground hover:bg-white/[0.06] transition-all";

/** Header links; Gaps and Ingest only where the API allows them (not the public demo). */
export function LibraryLinks() {
  const { mode } = usePublicDemo();
  return (
    <>
      <Link href="/watchers" className={LINK}>
        <Rss className="h-3.5 w-3.5" />
        Watchers
      </Link>
      {mode === "full" && (
        <>
          <Link href="/gaps" className={LINK}>
            <AlertTriangle className="h-3.5 w-3.5" />
            Gaps
          </Link>
          <Link href="/" className="flex items-center gap-1.5 h-9 px-4 rounded-lg border border-border bg-card text-sm font-medium text-foreground hover:bg-white/[0.06] hover:border-border/80 transition-all">
            <Plus className="h-3.5 w-3.5" />
            Ingest
          </Link>
        </>
      )}
    </>
  );
}
