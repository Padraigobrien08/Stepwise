"use client";

import { useEffect, useState, useSyncExternalStore } from "react";
import Link from "next/link";
import { useTheme } from "next-themes";
import { Loader2, Moon, PanelLeft, Plus, Sun, Trash2 } from "lucide-react";
import { cn } from "@/lib/utils";
import type { ConvSummary } from "@/lib/conversations";
import { usePublicDemo } from "@/components/public-demo";
import { WorkspaceSelector } from "@/components/workspace-selector";

const ROW = "flex items-center gap-2.5 min-h-10 px-2.5 py-2 rounded-[10px] text-[15px] font-medium leading-snug text-left hover:bg-sidebar-accent transition-colors";
const ICON_BUTTON = "h-10 w-10 shrink-0 rounded-[10px] flex items-center justify-center text-muted-foreground hover:bg-sidebar-accent hover:text-foreground transition-colors";

export function Logo() {
  return (
    <svg width="22" height="17" viewBox="0 0 26 20" aria-hidden="true" className="fill-current">
      <rect y="14" width="8" height="6" rx="2" />
      <rect x="9" y="7" width="8" height="6" rx="2" />
      <rect x="18" width="8" height="6" rx="2" />
    </svg>
  );
}

export function SidebarToggle({ open, onClick }: { open: boolean; onClick: () => void }) {
  return (
    <button type="button" onClick={onClick} aria-label={open ? "Close sidebar" : "Open sidebar"}
      aria-expanded={open} className={ICON_BUTTON}>
      <PanelLeft className="h-5 w-5" strokeWidth={1.6} />
    </button>
  );
}

type Props = {
  onClose: () => void;
  history: ConvSummary[];
  currentId: string | null;
  onNew: () => void;
  onSelect: (id: string) => void;
  onDelete: (id: string) => void;
  libraryId: string;
  onLibraryChange: (id: string) => void;
  onAddTutorial: () => void;
  onJobsFinished: () => void;
};

export function Sidebar(p: Props) {
  const { mode } = usePublicDemo();
  return (
    <aside aria-label="Sidebar" className="h-full w-full flex flex-col gap-5 px-2.5 py-3 bg-sidebar text-sidebar-foreground overflow-y-auto">
      <div className="flex items-center justify-between pl-2.5">
        <span className="inline-flex items-center gap-2.5 text-lg font-bold tracking-[-0.01em]">
          <Logo />Stepwise
        </span>
        <SidebarToggle open onClick={p.onClose} />
      </div>

      <nav aria-label="Main" className="flex flex-col gap-px">
        <button type="button" onClick={p.onNew} className={ROW}>
          <Plus className="h-[18px] w-[18px]" strokeWidth={1.6} />New question
        </button>
        {mode === "full" && (
          <button type="button" onClick={p.onAddTutorial} className={ROW}>
            <Plus className="h-[18px] w-[18px]" strokeWidth={1.6} />Add tutorial
          </button>
        )}
        <div className="h-2" />
        <Link href="/tutorials" className={ROW}>Library</Link>
        <Link href="/eval" className={ROW}>Evals</Link>
        <Link href="/watchers" className={ROW}>Watchers</Link>
        {mode === "full" && <>
          <Link href="/admin" className={ROW}>Admin</Link>
          <Link href="/gaps" className={ROW}>Gaps</Link>
        </>}
      </nav>

      {mode === "full" && <RunningJobs libraryId={p.libraryId} onFinished={p.onJobsFinished} />}

      <div className="flex flex-col gap-px">
        <h2 className="mx-2.5 mb-1.5 text-sm font-medium text-muted-foreground">Recent</h2>
        {p.history.map(c => (
          <div key={c.id} className={cn("group relative rounded-[10px]", c.id === p.currentId && "bg-sidebar-accent")}>
            <button type="button" onClick={() => p.onSelect(c.id)} aria-current={c.id === p.currentId || undefined}
              className={cn(ROW, "w-full pr-11")}>
              <span className="line-clamp-2">{c.title}</span>
            </button>
            {/* Always visible on touch screens; on hover or focus elsewhere. */}
            <button type="button" onClick={() => p.onDelete(c.id)} aria-label={`Delete "${c.title}"`}
              className={cn(ICON_BUTTON, "absolute right-0 top-1/2 -translate-y-1/2",
                "[@media(hover:hover)]:opacity-0 group-hover:opacity-100 focus-visible:opacity-100")}>
              <Trash2 className="h-4 w-4" strokeWidth={1.6} />
            </button>
          </div>
        ))}
        <p className="mx-2.5 mt-2 text-sm leading-snug text-muted-foreground">Saved in this browser only</p>
      </div>

      <div className="mt-auto flex items-center justify-between gap-2 pl-2.5">
        <div className="flex flex-col gap-px min-w-0">
          <WorkspaceSelector libraryId={p.libraryId} onSelect={p.onLibraryChange} />
          {mode === "demo" && <span className="text-sm text-muted-foreground">Read-only demo</span>}
        </div>
        <ThemeToggle />
      </div>
    </aside>
  );
}

const subscribeNever = () => () => {};

function ThemeToggle() {
  const { resolvedTheme, setTheme } = useTheme();
  // The theme is only known in the browser; render a placeholder on the server.
  const mounted = useSyncExternalStore(subscribeNever, () => true, () => false);
  if (!mounted) return <span className="h-10 w-10" />;
  const dark = resolvedTheme === "dark";
  return (
    <button type="button" onClick={() => setTheme(dark ? "light" : "dark")}
      aria-label={dark ? "Switch to light mode" : "Switch to dark mode"} className={ICON_BUTTON}>
      {dark ? <Sun className="h-5 w-5" strokeWidth={1.6} /> : <Moon className="h-5 w-5" strokeWidth={1.6} />}
    </button>
  );
}

type Job = { job_id: string; status: string; stage: string | null; segments_done: number | null; segments_total: number | null };

function RunningJobs({ libraryId, onFinished }: { libraryId: string; onFinished: () => void }) {
  const [jobs, setJobs] = useState<Job[]>([]);

  useEffect(() => {
    let last = 0;
    const url = `/api/jobs?status=pending,running&library_id=${encodeURIComponent(libraryId)}`;
    async function poll() {
      try {
        const res = await fetch(url, { cache: "no-store" });
        if (!res.ok) return;
        const next: Job[] = await res.json();
        if (next.length < last) onFinished();
        last = next.length;
        setJobs(next);
      } catch {}
    }
    void poll();
    const id = setInterval(poll, 4000);
    return () => clearInterval(id);
  }, [libraryId, onFinished]);

  if (!jobs.length) return null;
  return (
    <div className="flex flex-col gap-px">
      <h2 className="mx-2.5 mb-1.5 text-sm font-medium text-muted-foreground">Adding</h2>
      {jobs.map(j => (
        <Link key={j.job_id} href={`/jobs/${j.job_id}`} className={cn(ROW, "text-muted-foreground")}>
          <Loader2 className="h-4 w-4 shrink-0 motion-safe:animate-spin" />
          <span className="flex-1 truncate capitalize">{j.stage || j.status}</span>
          {j.stage === "structuring" && j.segments_total && (
            <span className="tabular-nums">{j.segments_done ?? 0}/{j.segments_total}</span>
          )}
        </Link>
      ))}
    </div>
  );
}
