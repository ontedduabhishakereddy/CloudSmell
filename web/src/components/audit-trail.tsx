/**
 * The audit trail of one fix job (requirement 11): the scan's recommendations, the user's approvals, every
 * proposed change and every verification, each with file, line, rule, model, prompt version and time.
 * Read from /api/agent/audit (data/audit.jsonl); nothing here is computed on the page.
 */
import { useQuery } from "@tanstack/react-query";
import { ChevronDown, ScrollText } from "lucide-react";
import { useState } from "react";
import { agentApi, type AuditEntry } from "@/lib/api";
import { cn, plural } from "@/lib/utils";
import { DiffView } from "./diff-view";
import { ErrorBlock, Spinner } from "./states";
import { Badge, type BadgeProps } from "./ui/badge";

const EVENT: Record<string, { label: string; tone: BadgeProps["tone"] }> = {
  recommendation: { label: "Recommended", tone: "neutral" },
  approval: { label: "Approved by you", tone: "primary" },
  fix_proposed: { label: "Change proposed", tone: "warning" },
  verification: { label: "Verified", tone: "success" },
  chat: { label: "Chat answer", tone: "outline" },
};

const ACTION: Record<string, string> = {
  start_fix: "Started the fix",
  commit_pr: "Commit and pull request",
  apply_fix: "Applied the fix",
  apply_waivers: "Saved waivers",
};

function str(v: unknown): string | null {
  return typeof v === "string" && v ? v : null;
}

/** One plain sentence for what the record says. */
function what(e: AuditEntry): string {
  const d = e.detail ?? {};
  switch (e.event) {
    case "recommendation":
      return str(d.action) ?? str(d.message) ?? "Finding recorded";
    case "approval": {
      const base = ACTION[str(d.action) ?? ""] ?? "Approved";
      const extra = [
        typeof d.files === "number" ? plural(d.files, "file") : typeof d.files === "object" && Array.isArray(d.files) ? plural(d.files.length, "file") : null,
        typeof d.skipped === "number" && d.skipped > 0 ? `${d.skipped} removed by you` : null,
        str(d.pr_url),
        str(d.error) && `failed: ${d.error}`,
      ].filter(Boolean);
      return extra.length ? `${base} · ${extra.join(" · ")}` : base;
    }
    case "fix_proposed":
      return d.status === "fixed" ? "Fixed" : `Not fixed${str(d.reason) ? `: ${d.reason}` : ""}`;
    case "verification":
      return `${str(d.status) === "passed" ? "Passed" : str(d.status) === "failed" ? "Failed" : "Re-scan only"}${str(d.summary) ? ` · ${d.summary}` : ""}`;
    default:
      return str(d.question) ?? "";
  }
}

function useTrail(fixJob: string, enabled: boolean) {
  const job = useQuery({ queryKey: ["audit", "job", fixJob], queryFn: () => agentApi.audit({ fix_job: fixJob, limit: 1000 }), enabled });
  const analysis = job.data?.entries.find((e) => e.analysis)?.analysis ?? undefined;
  const recs = useQuery({
    queryKey: ["audit", "recommendations", analysis],
    queryFn: () => agentApi.audit({ analysis, event: "recommendation", limit: 1000 }),
    enabled: enabled && !!analysis,
  });
  const entries = [...(recs.data?.entries ?? []), ...(job.data?.entries ?? [])].sort((a, b) => a.at.localeCompare(b.at));
  return { entries, loaded: job.isSuccess, isFetching: job.isFetching, error: job.error ?? recs.error };
}

export function AuditTrail({ fixJob, defaultOpen = false, bare = false }: { fixJob: string; defaultOpen?: boolean; bare?: boolean }) {
  const [open, setOpen] = useState(defaultOpen);
  // On History the trail is loaded only when opened (one per fix); on the Fix page straight away.
  const { entries, loaded, isFetching, error } = useTrail(fixJob, open || !bare);
  return (
    <div className={cn(!bare && "overflow-hidden rounded-xl border border-border bg-card shadow-[0_1px_2px_rgba(15,23,42,0.04)]")}>
      <button
        type="button"
        onClick={() => setOpen(!open)}
        aria-expanded={open}
        className={cn("flex w-full cursor-pointer items-center gap-3 text-left", bare ? "py-1" : "px-5 py-3.5 hover:bg-muted/40")}
      >
        <ScrollText className="size-4 text-primary" />
        <span className="min-w-0 flex-1">
          <span className="block text-sm font-semibold">Audit trail</span>
          {!bare && (
            <span className="block text-xs text-muted-foreground">
              Every recommendation, approval, proposed change and check, with file, line, rule, model and time.
            </span>
          )}
        </span>
        {isFetching ? <Spinner /> : loaded && <Badge tone="outline">{plural(entries.length, "record")}</Badge>}
        <ChevronDown className={cn("size-4 text-muted-foreground transition-transform", open && "rotate-180")} />
      </button>
      {open && (
        <div className={cn(!bare && "border-t border-border")}>
          {error ? (
            <div className="p-4"><ErrorBlock error={error} /></div>
          ) : loaded && entries.length === 0 ? (
            <p className="px-5 py-4 text-[13px] text-muted-foreground">No records for this fix. Fixes made before the audit trail was added have none.</p>
          ) : (
            <div className="max-h-[480px] overflow-auto">
              <table className="w-full text-left text-[13px]">
                <thead className="sticky top-0 bg-muted/80 text-xs text-muted-foreground backdrop-blur">
                  <tr>
                    <th className="px-4 py-2 font-medium">Time</th>
                    <th className="px-4 py-2 font-medium">Event</th>
                    <th className="px-4 py-2 font-medium">Where</th>
                    <th className="px-4 py-2 font-medium">What</th>
                    <th className="px-4 py-2 font-medium">Model · prompt</th>
                  </tr>
                </thead>
                <tbody className="divide-y divide-border">
                  {entries.map((e) => <Row key={e.id} e={e} />)}
                </tbody>
              </table>
            </div>
          )}
          <p className="border-t border-border px-5 py-2.5 text-xs text-muted-foreground">
            Stored on the server in data/audit.jsonl. Each record also keeps the analyzer and rule-knowledge versions.
          </p>
        </div>
      )}
    </div>
  );
}

function Row({ e }: { e: AuditEntry }) {
  const [diff, setDiff] = useState(false);
  const ev = EVENT[e.event] ?? { label: e.event, tone: "outline" as const };
  const d = str(e.detail?.diff);
  return (
    <>
      <tr className="align-top">
        <td className="px-4 py-2.5 whitespace-nowrap text-xs text-muted-foreground" title={e.at}>{new Date(e.at).toLocaleString()}</td>
        <td className="px-4 py-2.5"><Badge tone={ev.tone}>{ev.label}</Badge></td>
        <td className="px-4 py-2.5 font-mono text-xs">
          {e.file ? <>{e.file}{e.line ? `:${e.line}` : ""}</> : <span className="text-muted-foreground">—</span>}
          {e.rule_id && <span className="ml-1.5 text-muted-foreground">{e.rule_id}</span>}
        </td>
        <td className="px-4 py-2.5">
          {what(e)}
          {d && (
            <button type="button" onClick={() => setDiff(!diff)} className="ml-2 cursor-pointer text-xs font-medium text-primary hover:underline">
              {diff ? "Hide change" : "Show change"}
            </button>
          )}
        </td>
        <td className="px-4 py-2.5 text-xs whitespace-nowrap text-muted-foreground">
          {e.model ?? e.provider ?? "—"}
          {e.prompt_version && <> · {e.prompt_version}</>}
        </td>
      </tr>
      {diff && d && (
        <tr>
          <td colSpan={5} className="px-4 pb-3"><DiffView diff={d} /></td>
        </tr>
      )}
    </>
  );
}
