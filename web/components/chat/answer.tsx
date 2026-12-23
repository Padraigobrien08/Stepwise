"use client";

import { Fragment, useState } from "react";
import Link from "next/link";
import { Check, ChevronDown, Copy, ThumbsDown, ThumbsUp } from "lucide-react";
import { cn } from "@/lib/utils";
import {
  fmtTime, groupByTutorial, hasVideoTimes, parseAnswer, stripCitations, stripFor, videoUrl, type Numbered,
} from "@/lib/answer";
import type { Message, StepResult } from "./types";

type Props = { msg: Message; question: string; libraryId: string; onRetry: () => void };

export function AssistantMessage({ msg, question, libraryId, onRetry }: Props) {
  if (msg.loading) {
    return <p className="text-base text-muted-foreground motion-safe:animate-pulse">Searching your tutorials</p>;
  }
  if (msg.error) {
    return (
      <div className="flex flex-col items-start gap-2">
        <p className="text-base text-foreground">{msg.error}</p>
        <button type="button" onClick={onRetry}
          className="-ml-2.5 min-h-10 px-2.5 rounded-[10px] text-[15px] font-medium hover:bg-accent transition-colors">
          Try again
        </button>
      </div>
    );
  }
  if (!msg.result) return null;
  const { answer, steps } = msg.result;
  if (!steps.length) {
    return (
      <div className="flex flex-col gap-1">
        <p className="text-base font-medium">No tutorial covers this yet</p>
        <p className="text-[15px] text-soft-foreground">Try different words, or check which topics the tutorials cover.</p>
      </div>
    );
  }
  return <Answered answer={answer} steps={steps} streaming={!!msg.answerStreaming} question={question} libraryId={libraryId} />;
}

function Answered({ answer, steps, streaming, question, libraryId }: {
  answer: string; steps: StepResult[]; streaming: boolean; question: string; libraryId: string;
}) {
  const groups = groupByTutorial(steps);
  const [openId, setOpenId] = useState<string | null>(groups[0]?.steps[0]?.step_id ?? null);
  const idByNumber = new Map(groups.flatMap(g => g.steps.map(s => [s.n, s.step_id] as const)));

  return (
    <div className="flex flex-col gap-7">
      <div className="flex flex-col gap-2.5">
        <p className="font-serif text-lg leading-[1.7] break-words">
          <AnswerText text={answer} steps={steps.length} streaming={streaming}
            onCite={n => setOpenId(idByNumber.get(n) ?? null)} />
          {streaming && <span aria-hidden className="inline-block w-0.5 h-[1.1em] ml-0.5 align-middle bg-foreground motion-safe:animate-pulse" />}
        </p>
        {!streaming && answer && <CopyButton text={stripCitations(answer)} />}
      </div>

      {groups.map(g => (
        <TutorialEvidence key={g.tutorialId} steps={g.steps} openId={openId} onOpen={setOpenId}
          question={question} libraryId={libraryId} />
      ))}
    </div>
  );
}

/** Answer text, with `code terms` in a muted chip and source numbers that open their step. */
function AnswerText({ text, steps, streaming, onCite }: {
  text: string; steps: number; streaming: boolean; onCite: (n: number) => void;
}) {
  return parseAnswer(text, steps, streaming).map((part, i) =>
    part.kind === "code"
      ? <code key={i} className="font-mono text-[15px] bg-muted px-[5px] py-0.5 rounded-[5px] [overflow-wrap:anywhere]">{part.text}</code>
      : part.kind === "cite"
        ? <button key={i} type="button" onClick={() => onCite(part.n)} aria-label={`Source ${part.n}`}
            className="mx-0.5 align-[0.1em] inline-flex font-sans"><SourceNumber n={part.n} /></button>
        : <Fragment key={i}>{part.text}</Fragment>,
  );
}

function CopyButton({ text }: { text: string }) {
  const [copied, setCopied] = useState(false);
  return (
    <button type="button"
      onClick={() => navigator.clipboard.writeText(text).then(() => { setCopied(true); setTimeout(() => setCopied(false), 1500); }, () => {})}
      className="self-start -ml-2.5 min-h-9 px-2.5 rounded-[10px] inline-flex items-center gap-2 text-[15px] font-medium text-muted-foreground hover:bg-accent transition-colors">
      {copied ? <Check className="h-[17px] w-[17px]" strokeWidth={1.6} /> : <Copy className="h-[17px] w-[17px]" strokeWidth={1.6} />}
      {copied ? "Copied" : "Copy answer"}
    </button>
  );
}

function TutorialEvidence({ steps, openId, onOpen, question, libraryId }: {
  steps: Numbered<StepResult>[]; openId: string | null; onOpen: (id: string | null) => void;
  question: string; libraryId: string;
}) {
  const first = steps[0];
  const length = first.tutorial_length_s ?? null;
  const strip = stripFor(steps, length);
  const range = strip && `${fmtTime(strip.start)} to ${fmtTime(strip.end)}${length != null ? ` of ${fmtTime(length)}` : ""}`;

  return (
    <div className="flex flex-col gap-3.5">
      <div className="flex flex-wrap items-baseline justify-between gap-x-4 gap-y-0.5">
        <h3 className="text-[15px] font-semibold">
          <Link href={`/tutorials/${first.tutorial_id}`} className="underline underline-offset-4 decoration-input">
            {first.tutorial_title ?? "Tutorial"}
          </Link>
        </h3>
        {range && <span className="text-sm tabular-nums text-muted-foreground">{range}</span>}
      </div>

      {strip && (
        <div className="relative h-[26px] rounded-[7px] bg-secondary overflow-hidden">
          {strip.sections.map(s => (
            <button key={s.stepId} type="button" onClick={() => onOpen(s.stepId)}
              aria-label={`Show step ${s.n}`}
              style={{ left: `${s.left}%`, width: `max(${s.width}%, 22px)` }}
              className="absolute inset-y-0 border-x-2 border-background bg-evidence text-evidence-foreground text-[13px] font-semibold leading-[22px]">
              {s.n}
            </button>
          ))}
        </div>
      )}

      <ol className="list-none m-0 p-0">
        {steps.map(s => (
          <StepRow key={s.step_id} step={s} open={openId === s.step_id}
            onToggle={() => onOpen(openId === s.step_id ? null : s.step_id)} question={question} libraryId={libraryId} />
        ))}
      </ol>
    </div>
  );
}

function SourceNumber({ n }: { n: number }) {
  return (
    <span className="shrink-0 h-[21px] min-w-[21px] px-1 rounded-md bg-evidence text-evidence-foreground text-[13px] font-semibold leading-[21px] text-center">
      {n}
    </span>
  );
}

function StepRow({ step, open, onToggle, question, libraryId }: {
  step: Numbered<StepResult>; open: boolean; onToggle: () => void; question: string; libraryId: string;
}) {
  const url = videoUrl(step);
  const bodyId = `step-${step.step_id}`;
  return (
    <li className="border-b border-border">
      <div className="flex items-center gap-3">
        <button type="button" onClick={onToggle} aria-expanded={open} aria-controls={bodyId}
          className="flex-1 min-w-0 min-h-[50px] py-2.5 flex items-center gap-3 text-left text-base font-medium leading-[1.4]">
          <SourceNumber n={step.n} />
          <span className="flex-1 min-w-0">{step.title ?? step.text}</span>
          <ChevronDown aria-hidden className={cn("h-4 w-4 shrink-0 text-muted-foreground transition-transform", open && "rotate-180")} strokeWidth={1.8} />
        </button>
        {url && hasVideoTimes(step) && (
          <a href={url} target="_blank" rel="noopener noreferrer"
            aria-label={`Watch step ${step.n} from ${fmtTime(step.timestamp_start!)}`}
            className="shrink-0 min-h-10 inline-flex items-center gap-1.5 text-[15px] font-semibold tabular-nums underline underline-offset-4 decoration-input">
            <svg width="11" height="12" viewBox="0 0 11 12" fill="currentColor" aria-hidden><path d="M1 .8v10.4L10.2 6z" /></svg>
            {fmtTime(step.timestamp_start!)}
          </a>
        )}
      </div>
      {open && (
        <div id={bodyId} className="pl-[33px] pb-3 flex flex-col gap-2">
          <p className="text-[15px] leading-[1.6] text-soft-foreground [overflow-wrap:anywhere]">{step.description ?? step.text}</p>
          {step.visual_reference && (
            // eslint-disable-next-line @next/next/no-img-element
            <img src={`/api/frame?path=${encodeURIComponent(step.visual_reference)}`} alt={`Screenshot for step ${step.n}`}
              className="max-h-64 w-auto self-start rounded-lg border border-border" />
          )}
          <div className="flex items-center justify-between gap-3">
            <span className="text-sm text-muted-foreground">
              Step {step.step_number}{step.tutorial_step_count ? ` of ${step.tutorial_step_count}` : ""} in this tutorial
            </span>
            <Feedback stepId={step.step_id} question={question} libraryId={libraryId} />
          </div>
        </div>
      )}
    </li>
  );
}

function Feedback({ stepId, question, libraryId }: { stepId: string; question: string; libraryId: string }) {
  const [given, setGiven] = useState<"up" | "down" | null>(null);
  function send(helpful: boolean) {
    setGiven(helpful ? "up" : "down");
    fetch("/api/feedback", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ query: question, step_id: stepId, helpful, library_id: libraryId }),
    }).catch(() => {});
  }
  const btn = "h-10 w-10 rounded-[10px] flex items-center justify-center text-muted-foreground hover:bg-accent transition-colors aria-pressed:text-foreground";
  return (
    <span className="flex">
      <button type="button" aria-label="This step helped" aria-pressed={given === "up"} onClick={() => send(true)} className={btn}>
        <ThumbsUp className="h-[18px] w-[18px]" strokeWidth={given === "up" ? 2.2 : 1.6} />
      </button>
      <button type="button" aria-label="This step did not help" aria-pressed={given === "down"} onClick={() => send(false)} className={btn}>
        <ThumbsDown className="h-[18px] w-[18px]" strokeWidth={given === "down" ? 2.2 : 1.6} />
      </button>
    </span>
  );
}
