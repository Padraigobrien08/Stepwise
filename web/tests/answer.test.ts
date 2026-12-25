// The answer view's pure logic: numbering, grouping and the video strip.
import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { describe, test } from "node:test";

import {
  EXAMPLE_QUESTIONS,
  fmtTime,
  groupByTutorial,
  hasVideoTimes,
  historyFor,
  parseAnswer,
  stripCitations,
  stripFor,
  videoUrl,
  type AnswerPart,
  type AnswerStep,
} from "../lib/answer.ts";

const step = (id: string, tutorial: string, start: number | null, end: number | null,
              source_type = "youtube"): AnswerStep =>
  ({ step_id: id, tutorial_id: tutorial, source_type, video_id: "vid", timestamp_start: start, timestamp_end: end });

describe("groupByTutorial", () => {
  test("numbers steps in returned order and groups them by tutorial", () => {
    const groups = groupByTutorial([
      step("a1", "A", 10, 20), step("b1", "B", 5, 9), step("a2", "A", 30, 40),
    ]);
    assert.deepEqual(groups.map(g => g.tutorialId), ["A", "B"]);
    assert.deepEqual(groups[0].steps.map(s => [s.step_id, s.n]), [["a1", 1], ["a2", 3]]);
    assert.deepEqual(groups[1].steps.map(s => [s.step_id, s.n]), [["b1", 2]]);
  });
});

describe("stripFor", () => {
  const numbered = (steps: AnswerStep[]) => groupByTutorial(steps)[0].steps;

  test("spans 33 s before the first step to 32 s after the last", () => {
    // Returned out of time order, as the API does.
    const strip = stripFor(numbered([step("x", "T", 500, 560), step("y", "T", 453, 500)]), 1746)!;
    assert.equal(strip.start, 420);
    assert.equal(strip.end, 592);
    const [x, y] = strip.sections.sort((a, b) => a.n - b.n);
    assert.equal(x.n, 1);
    assert.ok(Math.abs(y.left - (33 / 172) * 100) < 1e-9);
    assert.ok(Math.abs(x.left + x.width - (140 / 172) * 100) < 1e-9);
  });

  test("is kept within the video", () => {
    const strip = stripFor(numbered([step("x", "T", 10, 20), step("y", "T", 100, 110)]), 120)!;
    assert.equal(strip.start, 0);
    assert.equal(strip.end, 120);
  });

  test("ignores a length shorter than the steps", () => {
    const strip = stripFor(numbered([step("x", "T", 100, 200)]), 150)!;
    assert.equal(strip.end, 232);
  });

  test("draws a step with no end time up to the next step, or as a point if last", () => {
    const strip = stripFor(numbered([step("x", "T", 100, null), step("y", "T", 160, null)]), null)!;
    const [x, y] = strip.sections.sort((a, b) => a.n - b.n);
    assert.ok(Math.abs(x.width - (60 / 125) * 100) < 1e-9);
    assert.equal(y.width, 0);
  });

  test("returns null for steps without video times", () => {
    assert.equal(stripFor(numbered([step("x", "T", 0, null, "notion")]), null), null);
    assert.equal(stripFor(numbered([step("x", "T", null, null)]), null), null);
    assert.equal(stripFor([], null), null);
  });
});

describe("hasVideoTimes and videoUrl", () => {
  test("only youtube and video steps have real times; only youtube links out", () => {
    assert.equal(hasVideoTimes(step("x", "T", 5, 9, "video")), true);
    assert.equal(hasVideoTimes(step("x", "T", 0, 60, "notion")), false);
    assert.equal(hasVideoTimes(step("x", "T", 0, null, "image")), false);
    assert.equal(videoUrl(step("x", "T", 75.4, 80)), "https://youtu.be/vid?t=75");
    assert.equal(videoUrl(step("x", "T", 75, 80, "video")), null);
    assert.equal(videoUrl(step("x", "T", 0, 60, "notion")), null);
  });
});

test("fmtTime", () => {
  assert.equal(fmtTime(0), "0:00");
  assert.equal(fmtTime(75.9), "1:15");
  assert.equal(fmtTime(1746), "29:06");
  assert.equal(fmtTime(3725), "1:02:05");
});

test("every example question is one the library answers", () => {
  // A suggestion that returns "nothing found" makes the demo look fake.
  const evalSet = JSON.parse(readFileSync(new URL("../../scripts/eval_queries.json", import.meta.url), "utf8"));
  for (const q of EXAMPLE_QUESTIONS) {
    const match = evalSet.queries.find((c: { ticket: string }) => c.ticket === q);
    assert.ok(match, `"${q}" is not in scripts/eval_queries.json`);
    assert.equal(match.coverage, "full", `"${q}" has coverage ${match.coverage}`);
  }
});

const cites = (parts: AnswerPart[]) => parts.filter(p => p.kind === "cite").map(p => (p as { n: number }).n);
const plain = (parts: AnswerPart[]) => parts.map(p => p.kind === "cite" ? `<${p.n}>` : p.kind === "code" ? `\`${p.text}\`` : p.text).join("");

test("source numbers become parts; numbers with no step are dropped with their space", () => {
  const parts = parseAnswer("Copy the secret [1]. Paste it [2, 3] then restart [9].", 3);
  assert.deepEqual(cites(parts), [1, 2, 3]);
  assert.equal(plain(parts), "Copy the secret <1>. Paste it <2><3> then restart.");
});

test("a marker inside a code term is code, not a source number", () => {
  const parts = parseAnswer("Read `args[1]` first [1].", 2);
  assert.deepEqual(parts.filter(p => p.kind === "code"), [{ kind: "code", text: "args[1]" }]);
  assert.deepEqual(cites(parts), [1]);
});

test("a marker split across streamed tokens is hidden until it is complete", () => {
  assert.equal(plain(parseAnswer("Open settings [", 2, true)), "Open settings");
  assert.equal(plain(parseAnswer("Open settings [1,", 2, true)), "Open settings");
  assert.equal(plain(parseAnswer("Open settings [1]", 2, true)), "Open settings <1>");
  // Once streaming ends, a stray bracket is the model's text and is shown.
  assert.equal(plain(parseAnswer("Open settings [", 2)), "Open settings [");
});

test("a repeated number in one marker is shown once", () => {
  assert.deepEqual(cites(parseAnswer("Do it [2, 2].", 2)), [2]);
});

test("stripCitations removes markers but not code", () => {
  assert.equal(stripCitations("Copy the secret [1]. Use `args[1]` [2, 3]."), "Copy the secret. Use `args[1]`.");
});

test("history is the exchanges before the question being asked, without markers", () => {
  const past = [
    { role: "user" as const, text: "q1" },
    { role: "assistant" as const, result: { answer: "Do it [1]." } },
    { role: "user" as const, text: "q2" },
    { role: "assistant" as const, error: "failed" },           // no answer: left out
  ];
  assert.deepEqual(historyFor(past), [
    { role: "user", text: "q1" },
    { role: "assistant", text: "Do it." },
    { role: "user", text: "q2" },
  ]);
});

test("history keeps only the last 6 messages", () => {
  const past = Array.from({ length: 10 }, (_, i) => ({ role: "user" as const, text: `q${i}` }));
  assert.deepEqual(historyFor(past).map(m => m.text), ["q4", "q5", "q6", "q7", "q8", "q9"]);
});

test("markdown bold shows as plain text, not asterisks", () => {
  assert.equal(plain(parseAnswer("Go to **Developers → API Keys** [1].", 1)), "Go to Developers → API Keys <1>.");
  // Inside a code term, asterisks are code.
  assert.deepEqual(parseAnswer("Run `a**b**c`.", 1).filter(p => p.kind === "code"), [{ kind: "code", text: "a**b**c" }]);
  // While streaming, an opening "**" with no close yet is hidden until it closes.
  assert.equal(plain(parseAnswer("Go to **Develo", 1, true)), "Go to Develo");
  assert.equal(stripCitations("Go to **Settings** [1]."), "Go to Settings.");
});
