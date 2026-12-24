/** Eval runs as GET /eval/runs returns them (scripts/run_eval.py saves them). */

export type EvalMetrics = {
  answerable_retrieval: { total: number; pass: number; partial: number; pass_rate: number; hit_rate: number };
  no_answer_calibration: { total: number; correct: number; accuracy: number };
  overall_support_success: { total: number; success: number; success_rate: number };
  /** Runs saved before the step labels (#113) don't have it. */
  step_retrieval?: { total: number; hit: number; at_1: number; hit_rate: number; tutorial_only: string[] };
  errors: number;
  bleed_queries: number;
};

export type EvalRun = {
  id: string;
  created_at: string;
  finished_at: string;
  dataset_path: string;
  dataset_sha256: string;
  git_sha: string | null;
  config: {
    top_k?: number;
    git_dirty?: boolean;
    hyde_model?: string | null;
    embedding_model?: string;
    transport?: string;
    retrieval?: Record<string, number>;
  };
  metrics: EvalMetrics;
};

export type EvalCase = {
  case_id: string;
  query: string;
  coverage: "full" | "partial" | "none";
  verdict: "PASS" | "PARTIAL" | "MISS" | "ERROR";
  first_hit_rank: number | null;
  expected_video_ids: string[] | null;
  retrieved: { step_id: string; video_id: string | null }[] | null;
  error: string | null;
};

/** "2026-12-22 13:18 UTC": rendered on the server, so say which zone. */
export function utcMinute(iso: string): string {
  return new Date(iso).toISOString().slice(0, 16).replace("T", " ") + " UTC";
}

export function commitLabel(run: EvalRun): string {
  if (!run.git_sha) return "unknown";
  return run.git_sha.slice(0, 7) + (run.config.git_dirty ? " + changes" : "");
}

export function setupLabel(run: EvalRun): string {
  const hyde = run.config.hyde_model ? `HyDE (${run.config.hyde_model})` : "no HyDE";
  return `top ${run.config.top_k ?? "?"} · ${hyde}`;
}
