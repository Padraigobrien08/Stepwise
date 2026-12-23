"use client";

import { useCallback, useEffect, useRef, useState } from "react";
import { Plus } from "lucide-react";
import { cn } from "@/lib/utils";
import { EXAMPLE_QUESTIONS, stripCitations } from "@/lib/answer";
import {
  type ConvSummary, loadHistory, loadMessages, makeTitle, persistConversation, removeConversation,
} from "@/lib/conversations";
import { IngestModal } from "@/components/ingest-modal";
import { usePublicDemo, type DemoStatus } from "@/components/public-demo";
import { AssistantMessage } from "@/components/chat/answer";
import { QuestionBox } from "@/components/chat/question-box";
import { Sidebar, SidebarToggle } from "@/components/chat/sidebar";
import type { Message, Scope, Tutorial } from "@/components/chat/types";

const LIBRARY_KEY = "stepwise:libraryId";
const DEFAULT_LIBRARY_ID = "local";
const DEMO_MAX_QUERY_CHARS = 300;  // the API's DEMO_MAX_QUERY_CHARS default
const WIDE = "(min-width: 860px)";

/** The message in an API refusal: a 429 carries {detail: {message}}, a 422 {detail: "..."}. */
async function refusalMessage(res: Response): Promise<string> {
  try {
    const body = await res.json();
    const detail = body?.detail;
    if (typeof detail?.message === "string") return detail.message;
    if (typeof detail === "string") return detail;
  } catch {}
  return "The question couldn't be answered. Please try again.";
}

function outOfQuestionsMessage(demo: DemoStatus): string {
  if (!demo.budget_available) return "The demo has used today's budget for AI answers. It resets at midnight UTC.";
  return `You've used the demo's questions for now. It allows ${demo.per_hour} an hour and ${demo.per_day} a day.`;
}

export default function Page() {
  // null: follow the screen width (open from 860px, closed below) without a flash.
  const [sidebarOpen, setSidebarOpen] = useState<boolean | null>(null);
  const [ingestOpen, setIngestOpen] = useState(false);
  const [refreshKey, setRefreshKey] = useState(0);

  const [history, setHistory] = useState<ConvSummary[]>([]);
  const [currentId, setCurrentId] = useState<string | null>(null);
  const [messages, setMessages] = useState<Message[]>([]);
  const [input, setInput] = useState("");
  const [scoped, setScoped] = useState<Scope>(null);
  const [libraryId, setLibraryId] = useState(DEFAULT_LIBRARY_ID);
  const [tutorials, setTutorials] = useState<Tutorial[]>([]);
  const { status: demo, refresh: refreshDemo } = usePublicDemo();

  const scrollRef = useRef<HTMLDivElement>(null);
  const textareaRef = useRef<HTMLTextAreaElement>(null);
  const currentIdRef = useRef<string | null>(null);
  const messagesRef = useRef<Message[]>([]);

  const outOfQuestions = demo !== null && (demo.questions_left === 0 || !demo.budget_available);

  useEffect(() => { setHistory(loadHistory()); }, []);

  // Restore the last-active workspace.
  useEffect(() => {
    const saved = localStorage.getItem(LIBRARY_KEY);
    if (saved) setLibraryId(saved);
  }, []);

  // The tutorials the question box can be scoped to.
  useEffect(() => {
    fetch(`/api/tutorials?library_id=${encodeURIComponent(libraryId)}`, { cache: "no-store" })
      .then(r => r.ok ? r.json() : [])
      .then(setTutorials)
      .catch(() => {});
  }, [libraryId, refreshKey]);

  // Auto-scope when arriving from the tutorials page via /?tutorial_id=...
  useEffect(() => {
    const tid = new URLSearchParams(window.location.search).get("tutorial_id");
    if (!tid) return;
    fetch(`/api/tutorials/${tid}`)
      .then(r => r.ok ? r.json() : null)
      .then(t => { if (t?.id) setScoped({ id: t.id, title: t.title }); })
      .catch(() => {});
  }, []);

  useEffect(() => {
    currentIdRef.current = currentId;
    messagesRef.current = messages;
  }, [currentId, messages]);

  useEffect(() => {
    const calm = window.matchMedia("(prefers-reduced-motion: reduce)").matches;
    scrollRef.current?.scrollTo({ top: scrollRef.current.scrollHeight, behavior: calm ? "auto" : "smooth" });
  }, [messages]);

  // Switching workspace: persist it and drop any tutorial scope (tutorials belong to a library).
  const changeLibrary = useCallback((id: string) => {
    setLibraryId(id);
    localStorage.setItem(LIBRARY_KEY, id);
    setScoped(null);
  }, []);

  const refreshTutorials = useCallback(() => setRefreshKey(k => k + 1), []);

  /** On a narrow screen the open sidebar covers the chat, so close it after a choice. */
  function closeIfNarrow() {
    if (!window.matchMedia(WIDE).matches) setSidebarOpen(false);
  }

  function toggleSidebar() {
    setSidebarOpen(v => !(v ?? window.matchMedia(WIDE).matches));
  }

  function startNew() { setCurrentId(null); setMessages([]); setScoped(null); closeIfNarrow(); }

  function selectConv(id: string) { setCurrentId(id); setMessages(loadMessages<Message>(id)); closeIfNarrow(); }

  function deleteConv(id: string) {
    removeConversation(id); setHistory(loadHistory());
    if (currentId === id) startNew();
  }

  async function submit(question: string) {
    const q = question.trim();
    if (!q) return;

    let convId = currentIdRef.current;
    let isNew = false;
    if (!convId) { convId = crypto.randomUUID(); isNew = true; setCurrentId(convId); currentIdRef.current = convId; }

    const userMsg: Message = { id: crypto.randomUUID(), role: "user", text: q, scopedTitle: scoped?.title };
    const pendingId = crypto.randomUUID();
    const next = [...messagesRef.current, userMsg, { id: pendingId, role: "assistant" as const, loading: true }];
    setMessages(next); messagesRef.current = next;
    setInput("");
    if (textareaRef.current) textareaRef.current.style.height = "auto";

    try {
      // History: the last 6 messages (3 exchanges) before the pending placeholder.
      const historyMsgs = messagesRef.current
        .filter(m => !m.loading && (m.text || m.result?.answer))
        .slice(-6)
        .map(m => ({ role: m.role, text: m.text ?? stripCitations(m.result?.answer ?? "") }));

      const res = await fetch("/api/query", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ query: q, library_id: libraryId, tutorial_id: scoped?.id, top_k: 5, history: historyMsgs }),
      });
      if (!res.ok) throw new Error(await refusalMessage(res));

      const reader = res.body!.getReader();
      const decoder = new TextDecoder();
      let buf = "";

      while (true) {
        const { done, value } = await reader.read();
        if (done) break;
        buf += decoder.decode(value, { stream: true });

        // Process all complete SSE lines
        const parts = buf.split("\n");
        buf = parts.pop() ?? "";

        for (const line of parts) {
          if (!line.startsWith("data: ")) continue;
          const evt = JSON.parse(line.slice(6));

          if (evt.type === "steps") {
            setMessages(prev => prev.map(m =>
              m.id === pendingId
                ? { ...m, loading: false, answerStreaming: true, result: { answer: "", steps: evt.steps } }
                : m
            ));
          } else if (evt.type === "token") {
            setMessages(prev => prev.map(m =>
              m.id === pendingId && m.result
                ? { ...m, result: { ...m.result, answer: m.result.answer + evt.text } }
                : m
            ));
          }
        }
      }

      // Save when the stream ends, whatever its last event: with no steps the API
      // sends no "done", and those questions used to be lost from Recent.
      setMessages(prev => {
        const updated = prev.map(m => m.id === pendingId ? { ...m, loading: false, answerStreaming: false } : m);
        const createdAt = isNew ? Date.now() : (loadHistory().find(c => c.id === convId)?.createdAt ?? Date.now());
        persistConversation({ id: convId!, title: makeTitle(q), createdAt, updatedAt: Date.now() }, updated);
        setHistory(loadHistory());
        return updated;
      });
    } catch (err) {
      setMessages(prev => prev.map(m =>
        m.id === pendingId ? { ...m, loading: false, answerStreaming: false, error: err instanceof Error ? err.message : "Something went wrong" } : m
      ));
    } finally {
      if (demo) refreshDemo();
    }
  }

  /** Drop a failed question and its error, then ask it again. */
  function retry(userIndex: number) {
    const question = messagesRef.current[userIndex]?.text;
    if (!question) return;
    const kept = messagesRef.current.slice(0, userIndex);
    setMessages(kept); messagesRef.current = kept;
    void submit(question);
  }

  // Classes for the "open by default from 860px" behaviour while sidebarOpen is null.
  const sidebarClass = sidebarOpen === null ? "hidden min-[860px]:flex" : sidebarOpen ? "flex" : "hidden";
  const slimRowClass = sidebarOpen === null ? "flex min-[860px]:hidden" : sidebarOpen ? "hidden" : "flex";
  const empty = messages.length === 0;

  const box = (
    <div className="w-full max-w-[760px] mx-auto px-5 pb-3.5 shrink-0">
      {demo && outOfQuestions && (
        <p role="status" className="mb-2 px-2.5 text-[15px] text-foreground">{outOfQuestionsMessage(demo)}</p>
      )}
      <QuestionBox value={input} onChange={setInput} onSubmit={() => submit(input)} disabled={outOfQuestions}
        maxLength={demo ? DEMO_MAX_QUERY_CHARS : undefined} tutorials={tutorials}
        scoped={scoped} onScope={setScoped} textareaRef={textareaRef} />
      {demo && !outOfQuestions && (
        <p role="status" className="mt-2 px-2.5 text-center text-sm text-muted-foreground">
          {demo.questions_left === 1 ? "1 question left" : `${demo.questions_left} questions left`}
        </p>
      )}
    </div>
  );

  return (
    <div className="flex h-full">
      <div className={cn(sidebarClass, "fixed inset-0 z-30 min-[860px]:static min-[860px]:w-[260px] min-[860px]:shrink-0")}>
        <Sidebar onClose={toggleSidebar} history={history} currentId={currentId} onNew={startNew}
          onSelect={selectConv} onDelete={deleteConv} libraryId={libraryId} onLibraryChange={changeLibrary}
          onAddTutorial={() => setIngestOpen(true)} onJobsFinished={refreshTutorials} />
      </div>

      <div className="flex-1 min-w-0 flex flex-col">
        <div className={cn(slimRowClass, "shrink-0 items-center justify-between px-2.5 py-2")}>
          <SidebarToggle open={false} onClick={toggleSidebar} />
          <button type="button" onClick={startNew} aria-label="New question"
            className="h-10 w-10 rounded-[10px] flex items-center justify-center text-muted-foreground hover:bg-accent hover:text-foreground transition-colors">
            <Plus className="h-5 w-5" strokeWidth={1.6} />
          </button>
        </div>

        {empty ? (
          <>
            <div className="flex-1 flex items-end justify-center px-5 py-6">
              <h1 className="mb-3 font-serif text-[34px] leading-[1.2] tracking-[-0.015em] text-center text-balance">
                What are you trying to do?
              </h1>
            </div>
            {box}
            <div className="flex-[1.3_1_auto] w-full max-w-[760px] mx-auto px-5 py-3 flex flex-col items-center gap-0.5">
              {EXAMPLE_QUESTIONS.map(q => (
                <button key={q} type="button" onClick={() => submit(q)} disabled={outOfQuestions}
                  className="min-h-10 px-2.5 py-2 rounded-[10px] text-[15px] font-medium leading-snug text-center hover:bg-accent disabled:text-muted-foreground disabled:hover:bg-transparent transition-colors">
                  {q}
                </button>
              ))}
            </div>
          </>
        ) : (
          <>
            <h1 className="sr-only">Conversation</h1>
            <div ref={scrollRef} role="region" aria-label="Conversation" tabIndex={0}
              className="flex-1 min-h-0 overflow-y-auto [scrollbar-width:thin]">
              <div className="max-w-[720px] mx-auto px-5 pt-8 pb-10 flex flex-col gap-7">
                {messages.map((msg, i) => msg.role === "user" ? (
                  <div key={msg.id} className="self-end max-w-[85%] flex flex-col items-end gap-1">
                    {msg.scopedTitle && <p className="text-sm text-muted-foreground">Scoped to {msg.scopedTitle}</p>}
                    <h2 className="px-4 py-[11px] rounded-2xl bg-secondary text-base leading-[1.45] font-medium break-words">{msg.text}</h2>
                  </div>
                ) : (
                  <AssistantMessage key={msg.id} msg={msg} question={messages[i - 1]?.text ?? ""} libraryId={libraryId}
                    onRetry={() => retry(i - 1)} />
                ))}
              </div>
            </div>
            {box}
          </>
        )}
      </div>

      {ingestOpen && (
        <IngestModal libraryId={libraryId} onClose={() => { setIngestOpen(false); refreshTutorials(); }} />
      )}
    </div>
  );
}
