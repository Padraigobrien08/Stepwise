import Link from "next/link";
import { notFound } from "next/navigation";
import { ArrowLeft } from "lucide-react";
import { fetchBackend } from "@/lib/backend";
import { cn } from "@/lib/utils";
import { commitLabel, setupLabel, utcMinute, type EvalCase, type EvalRun } from "@/lib/eval";

async function getRun(id: string): Promise<(EvalRun & { cases: EvalCase[] }) | null> {
  const res = await fetchBackend(`/eval/runs/${encodeURIComponent(id)}`, { cache: "no-store" });
  if (res.status === 404) return null;
  if (!res.ok) throw new Error(`Eval run ${id}: HTTP ${res.status}`);
  return res.json();
}

const VERDICT_STYLE: Record<EvalCase["verdict"], string> = {
  PASS: "text-primary bg-primary/10",
  PARTIAL: "text-amber-300 bg-amber-300/10",
  MISS: "text-destructive bg-destructive/10",
  ERROR: "text-destructive bg-destructive/10",
};

function Metric({ label, value, detail }: { label: string; value: string; detail: string }) {
  return (
    <div className="rounded-xl border border-border/50 bg-card px-4 py-3">
      <p className="text-xs text-muted-foreground mb-1">{label}</p>
      <p className="text-2xl font-semibold tabular-nums">{value}</p>
      <p className="text-xs text-muted-foreground mt-1">{detail}</p>
    </div>
  );
}

export default async function EvalRunPage({ params }: { params: Promise<{ id: string }> }) {
  const { id } = await params;
  const run = await getRun(id);
  if (!run) notFound();
  const m = run.metrics;

  return (
    <main className="max-w-6xl mx-auto px-6 py-14">
      <Link href="/eval" className="inline-flex items-center gap-1.5 text-sm text-muted-foreground hover:text-foreground mb-8">
        <ArrowLeft className="h-3.5 w-3.5" /> All runs
      </Link>

      <h1 className="text-2xl font-semibold tracking-tight mb-2">Eval run, {utcMinute(run.created_at)}</h1>
      <p className="text-xs font-mono text-muted-foreground mb-8">
        commit {commitLabel(run)} · {setupLabel(run)} · {run.config.embedding_model ?? "?"} ·{" "}
        {run.dataset_path} ({run.dataset_sha256.slice(0, 8)})
      </p>

      <div className="grid grid-cols-2 lg:grid-cols-4 gap-3 mb-10">
        <Metric label="Answerable pass" value={`${m.answerable_retrieval.pass_rate}%`}
          detail={`${m.answerable_retrieval.pass} of ${m.answerable_retrieval.total}: top step from an expected tutorial`} />
        <Metric label="In top k" value={`${m.answerable_retrieval.hit_rate}%`}
          detail={`also counts ${m.answerable_retrieval.partial} where it was lower down`} />
        <Metric label="No-answer correct" value={`${m.no_answer_calibration.accuracy}%`}
          detail={`${m.no_answer_calibration.correct} of ${m.no_answer_calibration.total}: returned nothing`} />
        <Metric label="Errors" value={String(m.errors)}
          detail={`queries with steps from outside the corpus: ${m.bleed_queries}`} />
      </div>

      <div className="rounded-xl border border-border/50 overflow-x-auto">
        <table className="w-full text-sm">
          <thead className="text-left text-xs text-muted-foreground border-b border-border/50">
            <tr>
              <th className="px-4 py-3 font-medium">Case</th>
              <th className="px-4 py-3 font-medium">Question</th>
              <th className="px-4 py-3 font-medium">Coverage</th>
              <th className="px-4 py-3 font-medium">Verdict</th>
              <th className="px-4 py-3 font-medium text-right">First hit</th>
            </tr>
          </thead>
          <tbody>
            {run.cases.map(c => (
              <tr key={c.case_id} className="border-b border-border/30 last:border-0 align-top">
                <td className="px-4 py-3 font-mono text-xs text-muted-foreground">{c.case_id}</td>
                <td className="px-4 py-3 max-w-xl">
                  {c.query}
                  {c.error && <p className="text-xs text-destructive mt-1">{c.error}</p>}
                </td>
                <td className="px-4 py-3 text-xs text-muted-foreground">{c.coverage}</td>
                <td className="px-4 py-3">
                  <span className={cn("text-[11px] font-mono font-semibold px-1.5 py-0.5 rounded", VERDICT_STYLE[c.verdict])}>
                    {c.verdict}
                  </span>
                </td>
                <td className="px-4 py-3 text-right tabular-nums text-xs">
                  {c.first_hit_rank ?? (c.coverage === "none" ? "" : "–")}
                </td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>
    </main>
  );
}
