import { useMutation } from "@tanstack/react-query";
import { ChevronDown, CircleCheck, CircleX, ExternalLink, FolderGit2, Hammer, Search, TriangleAlert } from "lucide-react";
import { useState } from "react";
import { useNavigate } from "react-router";
import type { RepoGuardrailAudit, ScanResult, WorkflowFileAudit, WorkflowIssue, WorkflowAuditSummary } from "@/lib/api";
import { benchApi, fixApi } from "@/lib/api";
import { recordFix } from "@/lib/review";
import { usePersistentJobId } from "@/lib/use-job";
import { cn, plural } from "@/lib/utils";
import { CodeView } from "./code-view";
import { Spinner } from "./states";
import { Badge } from "./ui/badge";
import { Button } from "./ui/button";
import { inputClass } from "./ui/select";

function hostOf(url: string) {
  try {
    return new URL(url).host.replace(/^www\./, "");
  } catch {
    return url;
  }
}

export function DocLinks({ docs }: { docs: string[] }) {
  return (
    <span className="flex flex-wrap gap-x-3 gap-y-1">
      {docs.map((u) => (
        <a key={u} href={u} target="_blank" rel="noreferrer noopener" className="inline-flex items-center gap-1 text-xs text-primary hover:underline">
          {hostOf(u)} <ExternalLink className="size-3" />
        </a>
      ))}
    </span>
  );
}

function SeverityTag({ severity }: { severity: "error" | "warning" }) {
  return <Badge tone={severity === "error" ? "danger" : "warning"}>{severity === "error" ? "Error" : "Warning"}</Badge>;
}

function IssueRow({ issue, onLine }: { issue: WorkflowIssue; onLine?: (n: number) => void }) {
  return (
    <li className="flex flex-col gap-1 py-2 sm:flex-row sm:items-start sm:gap-3">
      <div className="flex shrink-0 items-center gap-2">
        <SeverityTag severity={issue.severity} />
        <code className="font-mono text-xs font-semibold">{issue.rule_id}</code>
      </div>
      <div className="min-w-0 flex-1 text-[13px]">
        <p>
          <span className="font-medium">{issue.title}</span>
          <span className="text-muted-foreground"> — {issue.message}</span>
        </p>
        <p className="mt-0.5 flex flex-wrap items-center gap-x-3 gap-y-1 text-xs text-muted-foreground">
          {issue.line != null &&
            (onLine ? (
              <button onClick={() => onLine(issue.line!)} className="cursor-pointer font-mono hover:text-foreground hover:underline">
                line {issue.line}
              </button>
            ) : (
              <span className="font-mono">line {issue.line}</span>
            ))}
          {issue.job && <span>job <code className="font-mono">{issue.job}</code></span>}
          <DocLinks docs={issue.docs} />
        </p>
      </div>
    </li>
  );
}

function FileResult({ file, source }: { file: WorkflowFileAudit; source?: string }) {
  const [open, setOpen] = useState(!file.ok);
  const [line, setLine] = useState<number | null>(null);
  const errors = file.issues.filter((i) => i.severity === "error").length;
  return (
    <div className="rounded-lg border border-border">
      <button onClick={() => setOpen(!open)} className="flex w-full cursor-pointer items-center gap-2 px-3.5 py-2.5 text-left">
        {file.ok ? <CircleCheck className="size-4 shrink-0 text-success" /> : errors ? <CircleX className="size-4 shrink-0 text-danger" /> : <TriangleAlert className="size-4 shrink-0 text-warning" />}
        <code className="min-w-0 flex-1 truncate font-mono text-[13px]">{file.path}</code>
        <Badge tone={file.ok ? "success" : errors ? "danger" : "warning"}>{file.ok ? "All rules pass" : plural(file.issues.length, "issue")}</Badge>
        {!file.ok && <ChevronDown className={cn("size-4 shrink-0 text-muted-foreground transition-transform", open && "rotate-180")} />}
      </button>
      {open && !file.ok && (
        <div className="border-t border-border px-3.5 pb-2">
          <ul className="divide-y divide-border">
            {file.issues.map((i, n) => (
              <IssueRow key={n} issue={i} onLine={source ? setLine : undefined} />
            ))}
          </ul>
          {source && (
            <div className="mt-2 overflow-hidden rounded-lg border border-border">
              <CodeView
                code={source}
                lang="yaml"
                annotate={false}
                activeLine={line}
                className="max-h-80"
                lineClassName={(_, n) => (file.issues.some((i) => i.line === n) ? "bg-[var(--code-line-warning)] border-warning" : undefined)}
              />
            </div>
          )}
        </div>
      )}
    </div>
  );
}

export function AuditSummary({ summary }: { summary: WorkflowAuditSummary }) {
  const items = [
    { label: "Errors", value: summary.errors, tone: summary.errors ? "text-danger" : "" },
    { label: "Warnings", value: summary.warnings, tone: summary.warnings ? "text-warning" : "" },
  ];
  return (
    <dl className="grid grid-cols-2 gap-2">
      {items.map((it) => (
        <div key={it.label} className="rounded-lg bg-muted px-3 py-2.5">
          <dt className="text-xs text-muted-foreground">{it.label}</dt>
          <dd className={cn("text-xl font-semibold tabular-nums", it.tone)}>{it.value}</dd>
        </div>
      ))}
    </dl>
  );
}

/** What a workflow fix needs: the repository's guardrail files and where they came from (for Commit & PR). */
export interface WorkflowFixSource {
  files: Record<string, string>;
  repository: ScanResult["repository"] | null;
  label: string;
}

export const AUTO_FIXED = new Set(["GHA-001", "GHA-002", "GHA-004", "GHA-005", "GHA-006", "GHA-012", "GHA-015", "GHA-017", "GHA-018"]);

export function workflowSelection(workflows: WorkflowFileAudit[], repository: WorkflowIssue[], skipped: string[], minutes: string, owners: string) {
  const removed = new Set(skipped);
  const keyed = [
    ...workflows.flatMap((w) => w.issues.map((i) => ({ i, file: w.path }))),
    ...repository.map((i) => ({ i, file: i.path ?? "" })),
  ].map(({ i, file }) => ({ i, ref: { file, line: i.line ?? 1, rule_id: i.rule_id } }));
  const skip = keyed.filter((k) => removed.has(`${k.ref.file}:${k.ref.line}:${k.ref.rule_id}`)).map((k) => k.ref);
  const all = keyed.filter((k) => !removed.has(`${k.ref.file}:${k.ref.line}:${k.ref.rule_id}`)).map((k) => k.i);
  const fixable = all.filter((i) => AUTO_FIXED.has(i.rule_id) && (i.rule_id !== "GHA-018" || owners.trim())).length;
  const needsOwner = all.some((i) => i.rule_id === "GHA-018");
  const timeoutOk = /^\d+$/.test(minutes) && Number(minutes) >= 1 && Number(minutes) <= 360;
  return { keyed, all, skip, fixable, needsOwner, timeoutOk, removed };
}

/** Same flow as Fix All for code: start a fix job, follow it on the Fix page, review, then the pull request. */
export function FixWorkflowsPanel({
  source,
  workflows,
  repository,
  historyId,
  skipped = [],
  settings, onSettings, onChoose,
}: {
  source: WorkflowFixSource;
  workflows: WorkflowFileAudit[];
  repository: WorkflowIssue[];
  /** The scan's History entry: the fix is added to it. */
  historyId?: string;
  /** Keys (file:line:rule) of findings the user removed from the fix with ✕. */
  skipped?: string[];
  settings?: { minutes: string; owners: string };
  onSettings?: (value: { minutes: string; owners: string }) => void;
  onChoose?: () => void;
}) {
  const [, setJobId] = usePersistentJobId("autofix");
  const navigate = useNavigate();
  const [localMinutes, setMinutes] = useState("30");
  const [localOwners, setOwners] = useState("");
  const { minutes, owners } = settings ?? { minutes: localMinutes, owners: localOwners };
  const { keyed, all, skip, fixable, needsOwner, timeoutOk, removed } = workflowSelection(workflows, repository, skipped, minutes, owners);
  const start = useMutation({
    mutationFn: () =>
      fixApi.workflows({
        files: source.files,
        repository: source.repository,
        label: source.label,
        timeout_minutes: Number(minutes),
        codeowners: owners.trim() || undefined,
        skip,
      }),
    onSuccess: (job) => {
      setJobId(job.id);
      recordFix(historyId, job.id, "guardrails");
      const findings = keyed
        .filter(({ ref }) => !removed.has(`${ref.file}:${ref.line}:${ref.rule_id}`))
        .map(({ ref, i }) => ({ ...ref, message: i.message, severity: i.severity }));
      navigate("/fix", { state: { jobId: job.id, findings } });
    },
  });
  if (!keyed.length) return null;
  return (
    <div className="space-y-3 rounded-lg border border-border px-4 py-3">
      <div className="flex flex-col gap-3 sm:flex-row sm:items-start">
        <div className="min-w-0 flex-1">
          <p className="text-[13px] font-semibold">
            GitHub Actions findings ({all.length}){skip.length > 0 && <span className="font-normal text-muted-foreground"> · {skip.length} removed by you</span>}
          </p>
          <p className="mt-0.5 text-xs text-muted-foreground">
            Pins actions to their commit SHA, upgrades deprecated versions, limits the token, adds job timeouts, moves{" "}
            <code className="font-mono">{"${{ }}"}</code> out of scripts and turns on Dependabot. Exact edits, no AI: every change is
            re-checked against all rules and shown for review before anything is committed.
          </p>
        </div>
        <Button onClick={onChoose ?? (() => start.mutate())} disabled={start.isPending || !timeoutOk || fixable === 0} className="shrink-0">
          {start.isPending ? <Spinner /> : <Hammer />} Fix workflows
        </Button>
      </div>
      <div className="flex flex-wrap items-center gap-x-6 gap-y-2 text-[13px]">
        <label className="flex items-center gap-2">
          <span className="text-muted-foreground">Job timeout</span>
          <input
            id="fix-timeout"
            inputMode="numeric"
            value={minutes}
            onChange={(e) => onSettings ? onSettings({ minutes: e.target.value.trim(), owners }) : setMinutes(e.target.value.trim())}
            aria-invalid={!timeoutOk}
            className={cn(inputClass, "h-8 w-16 text-center tabular-nums", !timeoutOk && "border-danger")}
          />
          <span className="text-muted-foreground">minutes</span>
        </label>
        {needsOwner && (
          <label className="flex w-full min-w-0 items-center gap-2 sm:w-auto">
            <span className="shrink-0 text-muted-foreground">Code owner</span>
            <input
              id="fix-codeowners"
              value={owners}
              onChange={(e) => onSettings ? onSettings({ minutes, owners: e.target.value }) : setOwners(e.target.value)}
              placeholder="@my-org/platform (optional)"
              className={cn(inputClass, "h-8 w-full min-w-0 font-mono sm:w-64")}
            />
          </label>
        )}
      </div>
      <p className="text-xs text-muted-foreground">
        Fixes up to {fixable} of {plural(all.length, "issue")}. Anything it cannot change safely is left as it is and listed with the reason
        {needsOwner && !owners.trim() && <>; add a code owner to also create the CODEOWNERS entry</>}.
      </p>
      {!timeoutOk && <p className="text-xs text-danger">Enter a timeout between 1 and 360 minutes.</p>}
      {start.error && <p className="text-xs text-danger">{start.error.message}</p>}
    </div>
  );
}

export function AuditResult({
  workflows,
  repository,
  summary,
  sources,
  fix,
}: {
  workflows: WorkflowFileAudit[];
  repository: WorkflowIssue[];
  summary: WorkflowAuditSummary;
  sources?: Record<string, string>;
  /** Show "Fix workflows" (needs the repository's files). */
  fix?: WorkflowFixSource;
}) {
  return (
    <div className="space-y-3">
      <AuditSummary summary={summary} />
      {fix && <FixWorkflowsPanel source={fix} workflows={workflows} repository={repository} />}
      {summary.workflows === 0 && (
        <p className="rounded-lg border border-dashed border-border px-4 py-3 text-[13px] text-muted-foreground">
          No GitHub Actions workflows found in <code className="font-mono">.github/workflows/</code>, so there is nothing to check.
        </p>
      )}
      {workflows.map((f) => (
        <FileResult key={f.path} file={f} source={sources?.[f.path]} />
      ))}
      {repository.length > 0 && (
        <div className="rounded-lg border border-border px-3.5 py-1">
          <p className="pt-2 text-xs font-medium text-muted-foreground">Repository settings</p>
          <ul className="divide-y divide-border">
            {repository.map((i, n) => (
              <IssueRow key={n} issue={{ ...i, message: `${i.message}${i.path ? ` (${i.path})` : ""}` }} />
            ))}
          </ul>
        </div>
      )}
    </div>
  );
}

/** Paste a GitHub repository link and check its workflows against every guardrail rule. */
export function RepoGuardrailCheck() {
  const [url, setUrl] = useState("");
  const check = useMutation({ mutationFn: (u: string) => benchApi.guardrailsGithub(u) });
  const result: RepoGuardrailAudit | undefined = check.data;
  return (
    <div className="space-y-4">
      <form
        className="flex flex-col gap-2 sm:flex-row"
        onSubmit={(e) => {
          e.preventDefault();
          if (url.trim()) check.mutate(url.trim());
        }}
      >
        <div className="relative flex-1">
          <FolderGit2 className="pointer-events-none absolute top-1/2 left-3 size-4 -translate-y-1/2 text-muted-foreground" />
          <input
            value={url}
            onChange={(e) => setUrl(e.target.value)}
            placeholder="https://github.com/owner/repo"
            aria-label="GitHub repository URL"
            className={cn(inputClass, "pl-9 font-mono")}
          />
        </div>
        <Button type="submit" disabled={!url.trim() || check.isPending}>
          {check.isPending ? <Spinner /> : <Search />} Check workflows
        </Button>
      </form>
      <p className="text-xs text-muted-foreground">
        Only <code className="font-mono">.github/workflows/*.yml</code>, Dependabot/Renovate config and <code className="font-mono">CODEOWNERS</code> are downloaded. Public repositories need no login.
      </p>
      {check.error && <p className="text-[13px] text-danger">{check.error.message}</p>}
      {result && (
        <div className="space-y-3">
          <p className="text-[13px]">
            <a href={result.target.url} target="_blank" rel="noreferrer noopener" className="font-mono font-semibold hover:underline">
              {result.target.owner}/{result.target.repo}
            </a>
            {result.target.commit && <span className="text-muted-foreground"> at {result.target.commit}</span>}
            <span className="text-muted-foreground"> · {result.summary.rules_checked} rules checked</span>
          </p>
          <AuditResult
            workflows={result.workflows}
            repository={result.repository}
            summary={result.summary}
            sources={result.files}
            fix={{ files: result.files, repository: result.target, label: `${result.target.owner}/${result.target.repo}` }}
          />
        </div>
      )}
    </div>
  );
}
