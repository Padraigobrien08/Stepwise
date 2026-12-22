/** Stands in for a page whose data the public demo doesn't serve. */
export function DemoNotice({ children }: { children: React.ReactNode }) {
  return (
    <div className="rounded-xl border border-dashed border-border/60 px-6 py-12 text-center text-sm text-muted-foreground max-w-xl mx-auto leading-relaxed">
      {children}
    </div>
  );
}
