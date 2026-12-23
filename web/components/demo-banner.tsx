/**
 * Persistent "DEMO MODE" marker, shown only when NEXT_PUBLIC_DEMO_MODE=1.
 * Keeps the no-key demo from ever being mistaken for a live production instance.
 * Sits above the page in the normal flow, so it covers nothing. Server
 * component — no client JS.
 */
export function DemoBanner() {
  if (process.env.NEXT_PUBLIC_DEMO_MODE !== "1") return null;

  return (
    <div className="shrink-0 flex justify-center py-1.5 border-b border-border">
      <div className="flex items-center gap-2 text-sm font-semibold text-foreground">
        DEMO MODE
        <span className="font-normal text-primary">· canned answers, no live AI</span>
      </div>
    </div>
  );
}
