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

// Words, not coloured chips: only failures are marked, and in text colour.
const VERDICT_STYLE: Record<EvalCase["verdict"], string> = {
  PASS: "text-foreground",
  PARTIAL: "text-soft-foreground",
  MISS: "text-destructive",
  ERROR: "text-destructive",
};

function Metric({ label, value, detail }: { label: string; value: string; detail: string }) {
  return (
    <div className="py-3 sm:px-5 sm:first:pl-0 border-b sm:border-b-0 sm:border-l sm:first:border-l-0 border-border">
      <dt className="text-sm text-muted-foreground mb-1">{label}</dt>
      <dd className="text-2xl font-semibold tabular-nums">{value}</dd>
      <dd className="text-sm text-muted-foreground mt-1">{detail}</dd>
    </div>
  );
}

export default async function EvalRunPage({ params }: { params: Promise<{ id: string }> }) {
  const { id } = await params;
  const run = await getRun(id);
  if (!run) notFound();
  const m = run.metrics;

  return (
    <div className="max-w-6xl mx-auto px-6 py-14">
      <Link href="/eval" className="inline-flex items-center gap-1.5 text-sm text-muted-foreground hover:text-foreground mb-8">
        <ArrowLeft className="h-3.5 w-3.5" /> All runs
      </Link>

      <h1 className="text-2xl font-semibold tracking-tight mb-2">Eval run, {utcMinute(run.created_at)}</h1>
      <p className="text-sm text-muted-foreground mb-8">
        commit {commitLabel(run)} · {setupLabel(run)} · {run.config.embedding_model ?? "?"} ·{" "}
        {run.dataset_path} ({run.dataset_sha256.slice(0, 8)})
      </p>

      <dl className="grid sm:grid-cols-2 lg:grid-cols-5 mb-10">
        <Metric label="Answerable pass" value={`${m.answerable_retrieval.pass_rate}%`}
          detail={`${m.answerable_retrieval.pass} of ${m.answerable_retrieval.total}: top step from an expected tutorial`} />
        <Metric label="In top k" value={`${m.answerable_retrieval.hit_rate}%`}
          detail={`also counts ${m.answerable_retrieval.partial} where it was lower down`} />
        <Metric label="No-answer correct" value={`${m.no_answer_calibration.accuracy}%`}
          detail={`${m.no_answer_calibration.correct} of ${m.no_answer_calibration.total}: returned nothing`} />
        <Metric label="Answering step" value={m.step_retrieval ? `${m.step_retrieval.hit_rate}%` : "–"}
          detail={m.step_retrieval
            ? `${m.step_retrieval.hit} of ${m.step_retrieval.total}: a labelled answering step in the top k`
            : "not measured: this run is from before the step labels"} />
        <Metric label="Errors" value={String(m.errors)}
          detail={`queries with steps from outside the corpus: ${m.bleed_queries}`} />
      </dl>
      {m.step_retrieval?.tutorial_only.length ? (
        <p className="text-[15px] text-soft-foreground mb-10 -mt-4">
          Right tutorial, but no answering step: {m.step_retrieval.tutorial_only.join(", ")}
        </p>
      ) : null}

      {/* Focusable, so the table can be scrolled sideways from the keyboard on a phone. */}
      <div className="overflow-x-auto" tabIndex={0} role="region" aria-label="Every question in this run">
        <table className="w-full text-sm">
          <thead className="text-left text-sm text-muted-foreground border-b border-border whitespace-nowrap">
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
              <tr key={c.case_id} className="border-b border-border last:border-0 align-top">
                <td className="px-4 py-3 text-sm text-muted-foreground">{c.case_id}</td>
                <td className="px-4 py-3 max-w-xl">
                  {c.query}
                  {c.error && <p className="text-sm text-destructive mt-1">{c.error}</p>}
                </td>
                <td className="px-4 py-3 text-sm text-muted-foreground">{c.coverage}</td>
                <td className="px-4 py-3">
                  <span className={cn("text-sm font-semibold", VERDICT_STYLE[c.verdict])}>
                    {c.verdict}
                  </span>
                </td>
                <td className="px-4 py-3 text-right tabular-nums text-sm">
                  {c.first_hit_rank ?? (c.coverage === "none" ? "" : "–")}
                </td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>
    </div>
  );
}
