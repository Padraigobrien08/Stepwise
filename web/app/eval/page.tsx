import Link from "next/link";
import { ArrowLeft, FlaskConical } from "lucide-react";
import { fetchBackend } from "@/lib/backend";
import { commitLabel, setupLabel, utcMinute, type EvalRun } from "@/lib/eval";

async function getRuns(): Promise<EvalRun[] | null> {
  try {
    const res = await fetchBackend("/eval/runs", { cache: "no-store" });
    return res.ok ? res.json() : null;
  } catch {
    return null;
  }
}

export default async function EvalRunsPage() {
  const runs = await getRuns();

  return (
    <main className="max-w-6xl mx-auto px-6 py-14">
      <Link href="/" className="inline-flex items-center gap-1.5 text-sm text-muted-foreground hover:text-foreground mb-8">
        <ArrowLeft className="h-3.5 w-3.5" /> Chat
      </Link>
      <div className="mb-10 animate-fade-up">
        <div className="inline-flex items-center gap-1.5 px-2.5 py-1 rounded-full border border-primary/20 bg-primary/5 mb-4">
          <FlaskConical className="h-3 w-3 text-primary" />
          <span className="text-xs font-mono text-primary font-medium">Retrieval eval</span>
        </div>
        <h1 className="text-3xl font-semibold tracking-tight text-foreground mb-2">Eval runs</h1>
        <p className="text-sm text-muted-foreground max-w-2xl leading-relaxed">
          Each run scores retrieval on a fixed set of support questions. Answerable
          questions pass when the top step comes from an expected tutorial. Questions the
          library can&apos;t answer pass only when nothing comes back.
        </p>
      </div>

      {runs === null ? (
        <p className="text-sm text-muted-foreground">Couldn&apos;t load the eval runs.</p>
      ) : runs.length === 0 ? (
        <p className="text-sm text-muted-foreground">
          No runs saved yet. <code className="font-mono text-xs">python scripts/run_eval.py</code> saves one.
        </p>
      ) : (
        <div className="rounded-xl border border-border/50 overflow-x-auto">
          <table className="w-full text-sm">
            <thead className="text-left text-xs text-muted-foreground border-b border-border/50">
              <tr>
                <th className="px-4 py-3 font-medium">Started</th>
                <th className="px-4 py-3 font-medium">Commit</th>
                <th className="px-4 py-3 font-medium">Setup</th>
                <th className="px-4 py-3 font-medium text-right">Answerable pass</th>
                <th className="px-4 py-3 font-medium text-right">In top k</th>
                <th className="px-4 py-3 font-medium text-right">No-answer correct</th>
                <th className="px-4 py-3 font-medium text-right">Errors</th>
              </tr>
            </thead>
            <tbody>
              {runs.map(run => {
                const m = run.metrics;
                return (
                  <tr key={run.id} className="border-b border-border/30 last:border-0 hover:bg-white/[0.03]">
                    <td className="px-4 py-3 font-mono text-xs whitespace-nowrap">
                      <Link href={`/eval/${run.id}`} className="text-foreground hover:text-primary underline-offset-4 hover:underline">
                        {utcMinute(run.created_at)}
                      </Link>
                    </td>
                    <td className="px-4 py-3 font-mono text-xs text-muted-foreground whitespace-nowrap">{commitLabel(run)}</td>
                    <td className="px-4 py-3 text-xs text-muted-foreground whitespace-nowrap">{setupLabel(run)}</td>
                    <td className="px-4 py-3 text-right tabular-nums">
                      {m.answerable_retrieval.pass_rate}%
                      <span className="text-muted-foreground text-xs"> ({m.answerable_retrieval.pass}/{m.answerable_retrieval.total})</span>
                    </td>
                    <td className="px-4 py-3 text-right tabular-nums">{m.answerable_retrieval.hit_rate}%</td>
                    <td className="px-4 py-3 text-right tabular-nums">
                      {m.no_answer_calibration.accuracy}%
                      <span className="text-muted-foreground text-xs"> ({m.no_answer_calibration.correct}/{m.no_answer_calibration.total})</span>
                    </td>
                    <td className="px-4 py-3 text-right tabular-nums">{m.errors}</td>
                  </tr>
                );
              })}
            </tbody>
          </table>
        </div>
      )}
    </main>
  );
}
