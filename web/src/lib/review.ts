/**
 * Review of a scan on the website: the user's ratings (accuracy %) and
 * waivers (exclude / include findings). Used by the scan results page and the
 * AI assistant panel.
 */
import { useMutation } from "@tanstack/react-query";
import { useNavigate } from "react-router";
import { api, fixApi, historyApi, type Finding, type FindingRef, type GitHubScanResult, type ScanResult, type Verdict, type WaiverEntry } from "./api";
import { useScan, type ScanSession } from "./scan-store";
import { usePersistentJobId } from "./use-job";

export const WAIVERS_FILE = "cloudcostguard-waivers.yml";
export const CONFIG_FILE = ".cloudcostguard.yml";
export const PROJECT_FILES = new Set([WAIVERS_FILE, CONFIG_FILE]);

/** Same key as oracle/assistant.py finding_key. */
export const findingKey = (f: Pick<Finding, "file" | "line" | "rule_id">) => `${f.file}:${f.line}:${f.rule_id}`;

export function accuracy(session: ScanSession) {
  const ratings = session.ratings ?? {};
  let correct = 0;
  let rated = 0;
  for (const f of session.result.findings) {
    const v = ratings[findingKey(f)];
    if (v) {
      rated++;
      if (v === "correct") correct++;
    }
  }
  const total = session.result.findings.length;
  return { rated, correct, false_positive: rated - correct, unrated: total - rated, percent: rated ? Math.round((100 * correct) / rated) : null };
}

/** The findings the fix will work on: all of them except the ones removed with ✕. */
export function fixFindings(session: ScanSession): Finding[] {
  const skipped = new Set(session.skipped ?? []);
  return session.result.findings.filter((f) => !skipped.has(findingKey(f)));
}

/** Remove a finding from the fix (✕), or put it back. */
export function withSkipped(session: ScanSession, key: string, skip: boolean): ScanSession {
  const rest = (session.skipped ?? []).filter((k) => k !== key);
  return { ...session, skipped: skip ? [...rest, key] : rest };
}

/** Set (or clear) the user's verdict on findings. */
export function withRatings(session: ScanSession, refs: Pick<FindingRef, "key">[], verdict: Verdict | "clear"): ScanSession {
  const ratings = { ...(session.ratings ?? {}) };
  for (const r of refs) {
    if (verdict === "clear") delete ratings[r.key];
    else ratings[r.key] = verdict;
  }
  return { ...session, ratings };
}

/** Rescan the session's files after its waiver file changed. */
async function rescan(session: ScanSession, files: ScanSession["files"]): Promise<ScanResult> {
  const result = await api.scan(files);
  const prev = session.result;
  if (!prev.repository) return result;
  // A GitHub scan only kept the source of files with findings: keep what was
  // scanned on the server, and the repository for the pull request.
  return {
    ...result,
    repository: prev.repository,
    guardrails: prev.guardrails,
    scanned: prev.scanned,
    skipped: prev.skipped,
    summary: { ...result.summary, files_scanned: prev.summary.files_scanned },
  };
}

/** Add or remove waivers: updates cloudcostguard-waivers.yml in the session and rescans. */
export function useWaiverChange() {
  const { session, update } = useScan();
  return useMutation({
    mutationFn: async (change: { add?: WaiverEntry[]; remove?: WaiverEntry[] }) => {
      if (!session) throw new Error("No scan to change.");
      const out = await api.applyWaivers({ files: session.files.filter((f) => f.path === WAIVERS_FILE), ...change });
      const files = [...session.files.filter((f) => f.path !== WAIVERS_FILE), { path: out.path, content: out.content }];
      const result = await rescan(session, files);
      return { files, result };
    },
    onSuccess: ({ files, result }) => update((s) => ({ ...s, files, result, waiversEdited: true })),
  });
}

/** The waiver entry matching a waived finding (its index is in the scan result). */
export function waiverOf(result: ScanResult, f: { waiver: number }): WaiverEntry | undefined {
  return result.waivers?.[f.waiver];
}

function normalisePath(p: string) {
  return p.replace(/\\/g, "/").split("/").filter((s) => s && s !== "." && s !== "..").join("/");
}

export function codeFixInput(session: ScanSession, surface: "web" | "chat" = "web") {
  // Files with findings to fix, plus the waiver file and config so waived findings are not fixed.
  const toFix = fixFindings(session);
  if (!toFix.length) throw new Error("Every finding was removed from the fix. Put one back to fix it.");
  const skipped = new Set(session.skipped ?? []);
  const skip = session.result.findings
    .filter((f) => skipped.has(findingKey(f)))
    .map((f) => ({ file: f.file, line: f.line, rule_id: f.rule_id }));
  const withFindings = new Set(toFix.map((f) => f.file));
  const files = session.files.filter((f) => withFindings.has(normalisePath(f.path)) || PROJECT_FILES.has(normalisePath(f.path)));
  return {
    files,
    label: session.label,
    repository: session.result.repository ?? null,
    waivers_edited: session.waiversEdited ?? false,
    surface,
    skip,
  };
}

/**
 * Start Fix All for the current scan (the Scan page button, or Confirm on the chat's fix proposal).
 * Starting it is the user's approval to send the files to the LLM; the server records it in the audit trail.
 */
export function useStartFix(surface: "web" | "chat" = "web") {
  const { session, update } = useScan();
  const [, setJobId] = usePersistentJobId("autofix");
  const navigate = useNavigate();
  return useMutation({
    mutationFn: () => {
      if (!session) throw new Error("No scan loaded");
      return fixApi.start(codeFixInput(session, surface));
    },
    onSuccess: (job) => {
      setJobId(job.id);
      update((s) => ({ ...s, fixJobId: job.id }));
      recordFix(session?.historyId, job.id, "code");
      navigate("/fix", { state: { jobId: job.id, findings: session ? fixFindings(session) : [] } });
    },
  });
}

/** Add a fix job to the scan's History entry (best effort). */
export function recordFix(historyId: string | undefined, jobId: string, kind: "code" | "guardrails") {
  if (historyId) historyApi.patch(historyId, { fix: { job_id: jobId, kind } }).catch(() => {});
}

/** Label of a GitHub scan result (same as the Scan page). */
export function githubLabel(result: GitHubScanResult, fallback: string) {
  const r = result.repository;
  return r ? `${r.owner}/${r.repo}${r.folder ? `/${r.folder}` : ""}${r.commit ? ` @ ${r.commit}` : ""}` : fallback;
}
