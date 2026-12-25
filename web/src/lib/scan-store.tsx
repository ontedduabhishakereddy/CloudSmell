import { createContext, useCallback, useContext, useRef, useState, type ReactNode } from "react";
import { historyApi, type ChatAction, type ScanResult, type SourceFile, type Verdict } from "./api";
import { safeStorage } from "./utils";

export interface ChatMessage {
  role: "user" | "assistant";
  content: string;
  /** Actions the assistant returned with this message, and what became of exclude/include proposals. */
  actions?: (ChatAction & { status?: "pending" | "applied" | "cancelled" | "failed"; error?: string })[];
}

export interface ScanSession {
  label: string;
  files: SourceFile[];
  result: ScanResult;
  at: string;
  /** The user's verdict per finding key (file:line:rule); gives the accuracy %. */
  ratings?: Record<string, Verdict>;
  /** Waivers were added or removed on the website (the waiver file then goes into the pull request). */
  waiversEdited?: boolean;
  /** Finding keys (file:line:rule) the user removed from the fix with ✕; the fix leaves them as they are. */
  skipped?: string[];
  /** The AI assistant conversation about this scan. */
  chat?: ChatMessage[];
  /** The Fix All job started for this scan (the chat reports its diff and verification). */
  fixJobId?: string;
  /** Fix jobs started from one finding's AI Agent ("Generate fix"), per file. */
  fileFixJobs?: Record<string, string>;
  /** This scan's entry in History (fixes and the pull request are added to it). */
  historyId?: string;
  workflowSettings?: { minutes: string; owners: string };
}

const KEY = "ccg-last-scan";
const store = safeStorage("session");

function load(): ScanSession | null {
  const raw = store.get(KEY);
  if (!raw) return null;
  try {
    return JSON.parse(raw) as ScanSession;
  } catch {
    return null;
  }
}

const ScanContext = createContext<{
  session: ScanSession | null;
  save: (s: Omit<ScanSession, "at">) => void;
  ensureHistory: (scan: ScanSession) => Promise<string>;
  /** Change the current session (ratings, waivers, chat) without starting a new scan. */
  update: (fn: (s: ScanSession) => ScanSession) => void;
  clear: () => void;
}>({ session: null, save: () => {}, ensureHistory: async () => { throw new Error("Scan unavailable"); }, update: () => {}, clear: () => {} });

export function ScanProvider({ children }: { children: ReactNode }) {
  const [session, setSession] = useState<ScanSession | null>(load);

  const pendingHistory = useRef(new Map<string, Promise<string>>());
  const ensureHistory = useCallback((scan: ScanSession): Promise<string> => {
    if (scan.historyId) return Promise.resolve(scan.historyId);
    const pending = pendingHistory.current.get(scan.at);
    if (pending) return pending;
    const request = historyApi.save({ label: scan.label, files: scan.files, result: scan.result })
      .then(({ id }) => {
        setSession((prev) => {
          if (!prev || prev.at !== scan.at) return prev;
          const next = { ...prev, historyId: id };
          store.set(KEY, JSON.stringify(next));
          return next;
        });
        return id;
      }).finally(() => pendingHistory.current.delete(scan.at));
    pendingHistory.current.set(scan.at, request);
    return request;
  }, []);

  const save = useCallback((s: Omit<ScanSession, "at">) => {
    const next = { ...s, at: new Date().toISOString() };
    setSession(next);
    // Large uploads may exceed the storage quota; the in-memory copy still works.
    store.set(KEY, JSON.stringify(next));
    // A new scan goes into History (a scan reopened from History already has its id).
    if (!s.historyId) void ensureHistory(next).catch(() => {});
  }, [ensureHistory]);

  const update = useCallback((fn: (s: ScanSession) => ScanSession) => {
    setSession((prev) => {
      if (!prev) return prev;
      const next = fn(prev);
      store.set(KEY, JSON.stringify(next));
      return next;
    });
  }, []);

  const clear = useCallback(() => {
    setSession(null);
    store.set(KEY, null);
  }, []);

  return <ScanContext.Provider value={{ session, save, ensureHistory, update, clear }}>{children}</ScanContext.Provider>;
}

export const useScan = () => useContext(ScanContext);
