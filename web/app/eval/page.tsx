import Link from "next/link";
import { ArrowLeft } from "lucide-react";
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
    <div className="max-w-6xl mx-auto px-6 py-14">
      <Link href="/" className="inline-flex items-center gap-1.5 text-sm text-muted-foreground hover:text-foreground mb-8">
        <ArrowLeft className="h-3.5 w-3.5" /> Chat
      </Link>
      <div className="mb-10">
        <h1 className="text-3xl font-semibold tracking-tight text-foreground mb-2">Eval runs</h1>
        <p className="text-[15px] text-soft-foreground max-w-2xl leading-relaxed">
          Each run scores retrieval on a fixed set of support questions. Answerable
          questions pass when the top step comes from an expected tutorial. Questions the
          library can&apos;t answer pass only when nothing comes back.
        </p>
      </div>

      {runs === null ? (
        <p className="text-sm text-muted-foreground">Couldn&apos;t load the eval runs.</p>
      ) : runs.length === 0 ? (
        <p className="text-sm text-muted-foreground">
          No runs saved yet. <code className="text-sm">python scripts/run_eval.py</code> saves one.
        </p>
      ) : (
        <div className="overflow-x-auto">
          <table className="w-full text-sm">
            <thead className="text-left text-sm text-muted-foreground border-b border-border whitespace-nowrap">
              <tr>
                <th className="px-4 py-3 font-medium">Started</th>
                <th className="px-4 py-3 font-medium">Commit</th>
                <th className="px-4 py-3 font-medium">Setup</th>
                <th className="px-4 py-3 font-medium text-right">Answerable pass</th>
                <th className="px-4 py-3 font-medium text-right">In top k</th>
                <th className="px-4 py-3 font-medium text-right">Answering step</th>
                <th className="px-4 py-3 font-medium text-right">No-answer correct</th>
                <th className="px-4 py-3 font-medium text-right">Errors</th>
              </tr>
            </thead>
            <tbody>
              {runs.map(run => {
                const m = run.metrics;
                return (
                  <tr key={run.id} className="border-b border-border last:border-0 hover:bg-muted">
                    <td className="px-4 py-3 text-sm whitespace-nowrap">
                      <Link href={`/eval/${run.id}`} className="text-foreground underline underline-offset-4 decoration-input hover:decoration-foreground">
                        {utcMinute(run.created_at)}
                      </Link>
                    </td>
                    <td className="px-4 py-3 text-sm text-muted-foreground whitespace-nowrap">{commitLabel(run)}</td>
                    <td className="px-4 py-3 text-sm text-muted-foreground whitespace-nowrap">{setupLabel(run)}</td>
                    <td className="px-4 py-3 text-right tabular-nums">
                      {m.answerable_retrieval.pass_rate}%
                      <span className="text-muted-foreground text-sm"> ({m.answerable_retrieval.pass}/{m.answerable_retrieval.total})</span>
                    </td>
                    <td className="px-4 py-3 text-right tabular-nums">{m.answerable_retrieval.hit_rate}%</td>
                    <td className="px-4 py-3 text-right tabular-nums">
                      {m.step_retrieval ? <>
                        {m.step_retrieval.hit_rate}%
                        <span className="text-muted-foreground text-sm"> ({m.step_retrieval.hit}/{m.step_retrieval.total})</span>
                      </> : <span className="text-muted-foreground">–</span>}
                    </td>
                    <td className="px-4 py-3 text-right tabular-nums">
                      {m.no_answer_calibration.accuracy}%
                      <span className="text-muted-foreground text-sm"> ({m.no_answer_calibration.correct}/{m.no_answer_calibration.total})</span>
                    </td>
                    <td className="px-4 py-3 text-right tabular-nums">{m.errors}</td>
                  </tr>
                );
              })}
            </tbody>
          </table>
        </div>
      )}
    </div>
  );
}
