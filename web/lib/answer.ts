// Pure logic behind the answer view: source numbers, per-tutorial groups, and the
// video strip. No React here, so it is tested directly in tests/answer.test.ts.

/** The fields of a returned step this module reads. */
export type AnswerStep = {
  step_id: string;
  tutorial_id: string;
  source_type?: string;
  video_id?: string | null;
  source_url?: string;
  timestamp_start: number | null;
  timestamp_end: number | null;
};

export type Numbered<S> = S & { n: number };

export type TutorialGroup<S> = { tutorialId: string; steps: Numbered<S>[] };

/**
 * Questions the demo library answers in full (q03, q33, q02 in scripts/eval_queries.json),
 * each answered cleanly in both runs of scripts/eval_citations.py.
 */
export const EXAMPLE_QUESTIONS = [
  "How do I set up a webhook endpoint?",
  "Can I get paid out once a week instead of every day?",
  "Where do I get my publishable and secret keys?",
];

/**
 * Number the steps 1..n in the order the API returned them (the order the answer
 * will cite them in), then group them by tutorial, tutorials in order of first
 * appearance and each tutorial's steps by number.
 */
export function groupByTutorial<S extends AnswerStep>(steps: S[]): TutorialGroup<S>[] {
  const groups = new Map<string, Numbered<S>[]>();
  steps.forEach((step, i) => {
    const list = groups.get(step.tutorial_id) ?? [];
    list.push({ ...step, n: i + 1 });
    groups.set(step.tutorial_id, list);
  });
  return [...groups].map(([tutorialId, list]) => ({ tutorialId, steps: list }));
}

/**
 * Whether a step's times are real video times. Screenshot and Notion steps have
 * none (Notion's are made up at 60 seconds each), so they get no strip or time link.
 */
export function hasVideoTimes(step: AnswerStep): boolean {
  return (step.source_type === "youtube" || step.source_type === "video") && step.timestamp_start != null;
}

export const STRIP_LEAD_S = 33;
export const STRIP_TAIL_S = 32;

export type StripSection = { n: number; stepId: string; left: number; width: number };
export type Strip = { start: number; end: number; sections: StripSection[] };

/**
 * The part of the video an answer used: from 33 s before the first step to 32 s
 * after the last, kept within the video. Each step becomes a section at its real
 * start and end, as percentages of that window. A step without an end time is
 * drawn up to the next step's start, or as a point if it is last.
 * Returns null when any step lacks video times.
 */
export function stripFor<S extends AnswerStep>(steps: Numbered<S>[], lengthS?: number | null): Strip | null {
  if (steps.length === 0 || !steps.every(hasVideoTimes)) return null;
  const byStart = [...steps].sort((a, b) => a.timestamp_start! - b.timestamp_start!);
  const spans = byStart.map((s, i) => {
    const start = s.timestamp_start!;
    const end = s.timestamp_end ?? byStart[i + 1]?.timestamp_start ?? start;
    return { s, start, end: Math.max(end, start) };
  });
  const first = spans[0].start;
  const last = Math.max(...spans.map(x => x.end));
  const start = Math.max(0, first - STRIP_LEAD_S);
  const videoEnd = lengthS != null && lengthS >= last ? lengthS : Infinity;
  const end = Math.min(last + STRIP_TAIL_S, videoEnd);
  const width = end - start || 1;
  return {
    start,
    end,
    sections: spans.map(({ s, start: a, end: b }) => ({
      n: s.n,
      stepId: s.step_id,
      left: ((a - start) / width) * 100,
      width: ((b - a) / width) * 100,
    })),
  };
}

/** 75 -> "1:15", 3725 -> "1:02:05". */
export function fmtTime(secs: number): string {
  const t = Math.max(0, Math.floor(secs));
  const h = Math.floor(t / 3600), m = Math.floor((t % 3600) / 60), s = t % 60;
  const ss = s.toString().padStart(2, "0");
  return h ? `${h}:${m.toString().padStart(2, "0")}:${ss}` : `${m}:${ss}`;
}

/** A link that opens the video at the step, or null when there is none to open. */
export function videoUrl(step: AnswerStep): string | null {
  if (!hasVideoTimes(step)) return null;
  const ts = Math.round(step.timestamp_start ?? 0);
  if (step.source_type === "youtube" && step.video_id) return `https://youtu.be/${step.video_id}?t=${ts}`;
  return null;
}

/** A piece of answer text: plain, a `code term`, or a source number. */
export type AnswerPart =
  | { kind: "text"; text: string }
  | { kind: "code"; text: string }
  | { kind: "cite"; n: number };

const CODE = /(`[^`\n]+`)/;
// "[2]" or "[1, 3]", with any spaces before it (kept with a number, dropped without).
const CITE = /(\s*)\[(\d+(?:\s*,\s*\d+)*)\]/g;
// While streaming, a marker can arrive split across tokens: hide "[" or "[1," at the end.
const PARTIAL_CITE = /\s*\[[\d,\s]*$/;
// The prompt asks for backticks only, but answers sometimes use markdown bold.
// It's shown as plain text; an unclosed "**" (mid-stream) is hidden until it closes.
const BOLD = /\*\*([^*\n]+?)\*\*/g;
const unbold = (s: string) => s.replace(BOLD, "$1").replace(/\*\*/g, "");

/**
 * Splits an answer into text, code terms and source numbers. Numbers that match
 * no step (1..stepCount) are dropped, and markers inside code terms are left alone.
 */
export function parseAnswer(text: string, stepCount: number, streaming = false): AnswerPart[] {
  const parts: AnswerPart[] = [];
  const pieces = text.split(CODE);
  pieces.forEach((piece, i) => {
    if (i % 2 === 1) { parts.push({ kind: "code", text: piece.slice(1, -1) }); return; }
    piece = unbold(piece);
    if (streaming && i === pieces.length - 1) piece = piece.replace(PARTIAL_CITE, "");
    let last = 0;
    for (const m of piece.matchAll(CITE)) {
      const ns = [...new Set(m[2].split(",").map(Number))].filter(n => n >= 1 && n <= stepCount);
      const before = piece.slice(last, m.index) + (ns.length ? m[1] : "");
      if (before) parts.push({ kind: "text", text: before });
      for (const n of ns) parts.push({ kind: "cite", n });
      last = m.index + m[0].length;
    }
    if (piece.slice(last)) parts.push({ kind: "text", text: piece.slice(last) });
  });
  return parts;
}

/** The answer without source numbers, for "Copy answer" and the next question's history. */
export function stripCitations(text: string): string {
  return text.split(CODE).map((piece, i) => i % 2 ? piece : unbold(piece).replace(CITE, "")).join("");
}

type HistoryMessage = { role: "user" | "assistant"; text?: string; loading?: boolean; result?: { answer: string } };

/**
 * What the API gets as history: the last 6 messages that have text, without source
 * numbers. Pass only the messages before the question being asked: the API adds
 * that question itself, so including it would send it twice and push an older
 * exchange out of the 4 messages the answer prompt keeps.
 */
export function historyFor(messages: HistoryMessage[]): { role: "user" | "assistant"; text: string }[] {
  return messages
    .filter(m => !m.loading && (m.text || m.result?.answer))
    .slice(-6)
    .map(m => ({ role: m.role, text: m.text ?? stripCitations(m.result?.answer ?? "") }));
}
