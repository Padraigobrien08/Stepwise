// Past conversations, saved in this browser's localStorage only.

export type ConvSummary = {
  id: string;
  title: string;
  createdAt: number;
  updatedAt: number;
};

const HISTORY_KEY = "stepwise:convHistory";
const convKey = (id: string) => `stepwise:conv:${id}`;

export function loadHistory(): ConvSummary[] {
  if (typeof window === "undefined") return [];
  try { return JSON.parse(localStorage.getItem(HISTORY_KEY) || "[]"); }
  catch { return []; }
}

export function persistConversation<M extends { loading?: boolean }>(summary: ConvSummary, messages: M[]) {
  const clean = messages.filter(m => !m.loading);
  localStorage.setItem(convKey(summary.id), JSON.stringify(clean));
  const history = loadHistory();
  const idx = history.findIndex(c => c.id === summary.id);
  if (idx >= 0) history[idx] = summary; else history.unshift(summary);
  localStorage.setItem(HISTORY_KEY, JSON.stringify(history.slice(0, 50)));
}

export function loadMessages<M>(id: string): M[] {
  try { return JSON.parse(localStorage.getItem(convKey(id)) || "[]"); }
  catch { return []; }
}

export function removeConversation(id: string) {
  localStorage.removeItem(convKey(id));
  localStorage.setItem(HISTORY_KEY, JSON.stringify(loadHistory().filter(c => c.id !== id)));
}

export function makeTitle(q: string): string {
  const clean = q.replace(/[?!.,]+$/, "").trim();
  if (clean.length <= 50) return clean;
  const cut = clean.slice(0, 50);
  const lastSpace = cut.lastIndexOf(" ");
  return (lastSpace > 20 ? cut.slice(0, lastSpace) : cut) + "…";
}
