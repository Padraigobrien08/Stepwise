"use client";

import { useEffect, useRef, useState } from "react";
import { ArrowUp, ChevronDown } from "lucide-react";
import { cn } from "@/lib/utils";
import type { Scope, Tutorial } from "./types";

type Props = {
  value: string;
  onChange: (v: string) => void;
  onSubmit: () => void;
  disabled: boolean;
  maxLength?: number;
  tutorials: Tutorial[];
  scoped: Scope;
  onScope: (s: Scope) => void;
  textareaRef: React.RefObject<HTMLTextAreaElement | null>;
};

export function QuestionBox({ value, onChange, onSubmit, disabled, maxLength, tutorials, scoped, onScope, textareaRef }: Props) {
  const [menuOpen, setMenuOpen] = useState(false);
  const rootRef = useRef<HTMLFormElement>(null);

  // Escape or a click outside closes the menu.
  useEffect(() => {
    if (!menuOpen) return;
    const onDown = (e: MouseEvent) => { if (!rootRef.current?.contains(e.target as Node)) setMenuOpen(false); };
    const onKey = (e: KeyboardEvent) => { if (e.key === "Escape") setMenuOpen(false); };
    document.addEventListener("mousedown", onDown);
    document.addEventListener("keydown", onKey);
    return () => { document.removeEventListener("mousedown", onDown); document.removeEventListener("keydown", onKey); };
  }, [menuOpen]);

  function grow(el: HTMLTextAreaElement) {
    el.style.height = "auto";
    el.style.height = `${Math.min(el.scrollHeight, 200)}px`;
  }

  function pick(s: Scope) { onScope(s); setMenuOpen(false); textareaRef.current?.focus(); }

  const canSend = !disabled && value.trim().length > 0;

  return (
    <form ref={rootRef} onSubmit={e => { e.preventDefault(); if (canSend) onSubmit(); }}
      className="relative rounded-[20px] border border-input bg-card p-2 transition-colors focus-within:border-foreground">
      <label htmlFor="ask" className="sr-only">Your question</label>
      <textarea id="ask" ref={textareaRef} rows={1} value={value} maxLength={maxLength}
        disabled={disabled} placeholder="Ask about your tutorials"
        onChange={e => { onChange(e.target.value); grow(e.target); }}
        onKeyDown={e => { if (e.key === "Enter" && !e.shiftKey) { e.preventDefault(); if (canSend) onSubmit(); } }}
        className="block w-full min-h-11 resize-none bg-transparent px-2.5 py-[9px] text-[17px] leading-normal text-foreground placeholder:text-muted-foreground outline-none disabled:cursor-not-allowed" />

      <div className="flex items-center justify-between gap-2">
        <button type="button" onClick={() => setMenuOpen(v => !v)} aria-expanded={menuOpen} aria-haspopup="true"
          className="min-w-0 min-h-10 px-2.5 rounded-[10px] flex items-center gap-1.5 text-[15px] font-medium text-soft-foreground hover:bg-accent transition-colors">
          <span className="truncate">{scoped?.title ?? "All tutorials"}</span>
          <ChevronDown className="h-[15px] w-[15px] shrink-0" strokeWidth={1.6} />
        </button>
        <button type="submit" aria-label="Ask" disabled={!canSend}
          className="h-10 w-10 shrink-0 rounded-xl bg-primary text-primary-foreground flex items-center justify-center hover:bg-primary/90 disabled:bg-secondary disabled:text-muted-foreground disabled:cursor-not-allowed transition-colors">
          <ArrowUp className="h-5 w-5" strokeWidth={1.6} />
        </button>
      </div>

      {menuOpen && (
        <div role="group" aria-label="Search in"
          className="absolute z-20 left-0 bottom-[calc(100%+8px)] w-[420px] max-w-full max-h-[380px] overflow-y-auto p-1.5 rounded-2xl border border-border bg-popover shadow-[var(--menu-shadow)]">
          <ScopeRow label="All tutorials" on={!scoped} onPick={() => pick(null)} />
          {tutorials.map(t => (
            <ScopeRow key={t.id} label={t.title} detail={`${t.step_count} steps`} on={scoped?.id === t.id}
              onPick={() => pick({ id: t.id, title: t.title })} />
          ))}
        </div>
      )}
    </form>
  );
}

function ScopeRow({ label, detail, on, onPick }: { label: string; detail?: string; on: boolean; onPick: () => void }) {
  return (
    <button type="button" onClick={onPick} aria-pressed={on}
      className={cn("w-full flex items-center gap-2.5 min-h-10 px-2.5 py-2 rounded-[10px] text-left text-[15px] font-medium leading-snug hover:bg-accent transition-colors",
        on && "bg-accent")}>
      <span className="flex-1 min-w-0">{label}</span>
      {detail && <span className="shrink-0 text-sm font-normal text-muted-foreground">{detail}</span>}
    </button>
  );
}
