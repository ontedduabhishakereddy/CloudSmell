import {
  CircleCheck,
  CircleDashed,
  CircleX,
  Bot,
  Download,
  FileCode2,
  GitPullRequestArrow,
  ListChecks,
  ScanSearch,
  ShieldCheck,
  Wrench,
} from "lucide-react";
import { AuditTrail } from "@/components/audit-trail";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { useEffect, useMemo, useState } from "react";
import { Link, useLocation, useNavigate, useSearchParams } from "react-router";
import { CodeView } from "@/components/code-view";
import { DiffView } from "@/components/diff-view";
import { PageHeader } from "@/components/page-header";
import { SeverityBadge } from "@/components/severity";
import { ErrorBlock, LoadingBlock, Spinner } from "@/components/states";
import { Badge } from "@/components/ui/badge";
import { Button, buttonVariants } from "@/components/ui/button";
import { Card } from "@/components/ui/card";
import { Segmented } from "@/components/ui/segmented";
import { inputClass } from "@/components/ui/select";
import { AgentFlow } from "@/components/agent-card";
import { ConfirmDialog, WorkflowSteps } from "@/components/flow";
import { useScan } from "@/lib/scan-store";
import { StartFixDialog } from "@/components/fix-selection";
import { agentApi, fixApi, historyApi, type AgentReport, type AgentReportItem, type AutoFixResult, type FileFix, type Finding, type FixIssue } from "@/lib/api";
import { langForPath } from "@/lib/highlight";
import { useJob, usePersistentJobId } from "@/lib/use-job";
import { cn, plural } from "@/lib/utils";

export const FIX_JOB_KEY = "autofix";

export default function FixPage() {
  const [storedJob, setJob] = usePersistentJobId(FIX_JOB_KEY);
  const [params] = useSearchParams();
  const { session } = useScan();
  const choose = params.get("choose");
  const jobId = choose ? null : params.get("job") ?? storedJob;
  const history = useQuery({ queryKey: ["history"], queryFn: historyApi.list, staleTime: 0,
    refetchInterval: (q) => q.state.data?.entries.some((e) => e.fixes.some((f) => f.status === "running" || f.status === "queued")) ? 2000 : false });
  const entry = history.data?.entries.find((e) => e.fixes.some((f) => f.job_id === jobId))
    ?? history.data?.entries.find((e) => e.id === session?.historyId);
  const job = useJob<AutoFixResult>(jobId);
  const preview = useLocation().state as { jobId: string; findings: Finding[] } | null;
  const waitingIssues = useMemo<FixIssue[]>(() => {
    if (!preview || preview.jobId !== jobId) return [];
    return preview.findings.map((finding, index) => ({ ...finding, id: index + 1, status: "pending", reason: null }));
  }, [preview, jobId]);
  const waitingList = jobId && waitingIssues.length > 0
    ? <IssueList jobId={jobId} result={{ issues: waitingIssues, files: [], done: false }} />
    : null;

  const header = (
    <>
      <PageHeader
        title="Fix"
        description="The AI Agent fixes the findings from your scan, checks every change again and shows the results. Nothing is committed until you approve the pull request."
      />
      <WorkflowSteps current={1} />
      <Link to="/scan#next-fix" className={buttonVariants({ variant: "secondary", size: "sm" })}>Back to Next: Fix</Link>
      {history.error && <ErrorBlock error={history.error} />}
      {entry && (!!entry.fixes.length || Object.keys(entry.operations ?? {}).length > 0) && (
        <Card className="space-y-2 px-5 py-4">
          <h2 className="text-sm font-semibold">Fix history</h2>
          {entry.fixes.map((f) => <div key={f.job_id} className="flex items-center gap-3 text-sm">
            <Link to={`/fix?job=${f.job_id}`} onClick={() => setJob(f.job_id)} className="text-primary underline">
              {f.kind === "code" ? "Cloud Smell" : "GitHub Actions"}
            </Link>
            <span>{f.selection === "both" && "Both · "}{f.status ?? (f.done ? "done" : "pending")} · {new Date(f.at).toLocaleString()}</span>
          </div>)}
          {Object.entries(entry.operations ?? {}).flatMap(([id, op]) => Object.entries(op.errors).map(([kind, error]) =>
            <p className="text-sm text-danger" key={id + kind}>{op.selection === "both" && "Both · "}{kind === "code" ? "Cloud Smell" : "GitHub Actions"} failed to start: {error}</p>))}
        </Card>
      )}
    </>
  );

  if (choose && session && params.get("operation")) return <div className="space-y-6">{header}
    <StartFixDialog key={params.get("operation")} session={session} initial={choose === "guardrails" ? "guardrails" : "code"} operation={params.get("operation")!} />
  </div>;
  if (!jobId) {
    return (
      <div className="space-y-6">
        {header}
        <Card className="flex flex-col items-center gap-3 px-6 py-14 text-center">
          <Wrench className="size-6 text-muted-foreground" />
          <div>
            <p className="text-sm font-semibold">Nothing to fix yet</p>
            <p className="mt-1 text-[13px] text-muted-foreground">
              Scan your code first, then press <span className="font-medium">Fix with AI Agent</span> or <span className="font-medium">Fix workflows</span> at the bottom of the results.
            </p>
          </div>
          <Link to="/scan" className={buttonVariants({ size: "sm" })}><ScanSearch /> Go to Scan</Link>
        </Card>
      </div>
    );
  }
  if (job.isPending) return <div className="space-y-6">{header}{waitingList ?? <LoadingBlock label="Loading fix progress…" />}</div>;
  if (job.error) return <div className="space-y-6">{header}<ErrorBlock error={job.error} /></div>;

  const data = job.data!;
  const result = data.result;
  const running = data.status === "queued" || data.status === "running";
  return (
    <div className="space-y-6">
      {header}
      {data.status === "failed" && <ErrorBlock error={new Error(data.error ?? "The fix job failed")} />}
      {result ? (
        <>
          {!result.done && <ProgressCard result={result} running={running} elapsed={data.elapsed_seconds} />}
          {!result.done && <IssueList result={result} jobId={data.id} />}
          {result.done && <ResultsCard result={result} jobId={data.id} />}
          {result.done && <AgentReportCard result={result} jobId={data.id} />}
          {result.done && result.summary.files_changed > 0 && <Review files={result.files.filter((f) => f.fixed !== null)} />}
          {result.done && <ProceedForPr result={result} jobId={data.id} />}
          {result.done && <AuditTrail fixJob={data.id} />}
        </>
      ) : running && (
        <>
          {waitingList
            ? <p role="status" className="text-sm text-muted-foreground">{data.status === "queued" ? "Queued" : "Starting"} · {data.title}</p>
            : <LoadingBlock label={data.status === "queued" ? "Waiting for the fix job ahead of this one to finish…" : "Starting…"} />}
          {waitingList}
        </>
      )}
      <ActivityLog log={data.log} />
    </div>
  );
}

/** Every finding of the fix in the AI Agent's flow (Finding → SOT → What to Fix → Results). */
function AgentReportCard({ result, jobId }: { result: AutoFixResult; jobId: string }) {
  const fetched = useQuery({ queryKey: ["agent-report", jobId], queryFn: () => agentApi.report(jobId), retry: false });
  const [open, setOpen] = useState<number | null>(null);
  const report: AgentReport | undefined = fetched.data ?? result.agent_report;
  if (!report) return fetched.isPending ? <LoadingBlock label="Loading the AI Agent report…" /> : null;
  return (
    <Card className="overflow-hidden">
      <div className="border-b border-border px-5 py-3.5">
        <h2 className="text-sm font-semibold">How each finding was fixed</h2>
        <p className="mt-0.5 text-xs text-muted-foreground">Open a finding to see the AI Agent's Finding → SOT → What to Fix → Results.</p>
      </div>
      <ul className="divide-y divide-border">
        {report.items.map((it) => (
          <ReportItem key={it.issue} item={it} open={open === it.issue} onToggle={() => setOpen(open === it.issue ? null : it.issue)} />
        ))}
      </ul>
    </Card>
  );
}

function ReportItem({ item, open, onToggle }: { item: AgentReportItem; open: boolean; onToggle: () => void }) {
  const fixed = item.status === "fixed";
  return (
    <li>
      <button onClick={onToggle} aria-expanded={open} className="flex w-full cursor-pointer items-start gap-3 px-5 py-3 text-left hover:bg-muted/50">
        {fixed ? <CircleCheck className="mt-0.5 size-4 shrink-0 text-success" /> : <CircleX className="mt-0.5 size-4 shrink-0 text-danger" />}
        <div className="min-w-0 flex-1">
          <p className="text-[13px]">
            <span className="font-mono font-semibold">{item.rule_id}</span>{" "}
            {item.rule_name && <span className="font-medium">{item.rule_name}</span>}{" "}
            <span className="font-mono text-xs text-muted-foreground">{item.file}:{item.line}</span>
          </p>
          <p className="mt-0.5 text-xs text-muted-foreground">
            {fixed ? item.explanation?.expected_change : `Not fixed: ${item.not_fixed_reason ?? "no safe change was found"}`}
          </p>
        </div>
        {fixed && item.verification && (
          <Badge
            tone={item.verification.status === "failed" ? "danger" : "success"}
            className="shrink-0"
            title={item.verification.status === "not_verified" ? "The fixed file was checked again: it is still valid and the problem is gone. Your tests run in CI on the pull request." : undefined}
          >
            {item.verification.status === "failed" ? "Check failed" : item.verification.status === "passed" ? "Verified" : "Ready for review"}
          </Badge>
        )}
        {!fixed && (
          <Badge tone="warning" className="shrink-0" title={item.not_fixed_reason ?? "No safe automatic change was found."}>
            Needs manual fix
          </Badge>
        )}
      </button>
      {open && (
        <div className="px-5 pb-4">
          <AgentFlow card={item} fix={{ item }} initialStep={2} />
        </div>
      )}
    </li>
  );
}

/** The fix at a glance: accuracy of this run, how it was done, and whether it is ready to commit. */
function ResultsCard({ result, jobId }: { result: AutoFixResult; jobId: string }) {
  const s = result.summary;
  const workflows = result.kind === "guardrails";
  const pct = s.total ? Math.round((1000 * s.fixed) / s.total) / 10 : 0;
  const report = useQuery({ queryKey: ["agent-report", jobId], queryFn: () => agentApi.report(jobId), retry: false }).data ?? result.agent_report;
  const failed = report?.summary.failed ?? result.files.filter((f) => f.status === "failed" && f.fixed !== null).length;
  const ready = s.files_changed > 0 && failed === 0;
  const owner = result.issues.find((i) => i.rule_id === "GHA-018" && i.status === "not_fixed");
  return (
    <Card className="space-y-4 px-5 py-4">
      <div className="flex flex-wrap items-center gap-3">
        <h2 className="flex items-center gap-2 text-sm font-semibold"><ListChecks className="size-4 text-primary" /> Results</h2>
        <Badge tone={ready ? "success" : s.files_changed ? "danger" : "warning"} className="text-xs">
          {ready ? <><CircleCheck /> Ready to commit</> : s.files_changed ? <><CircleX /> Not ready to commit</> : "Nothing changed"}
        </Badge>
      </div>
      <dl className="grid gap-3 text-[13px] md:grid-cols-3">
        <div className="rounded-lg bg-muted/60 px-3 py-2.5">
          <dt className="text-xs font-semibold text-muted-foreground">Accuracy of this fix</dt>
          <dd className="mt-0.5 font-mono text-base font-semibold">{s.fixed} ÷ {s.total} = {pct}%</dd>
          <dd className="text-xs text-muted-foreground">{s.fixed} of {plural(s.total, "finding")} were gone when the changed files were checked again.</dd>
        </div>
        <div className="rounded-lg bg-muted/60 px-3 py-2.5">
          <dt className="text-xs font-semibold text-muted-foreground">How the fixes were done</dt>
          <dd className="mt-0.5 flex items-center gap-1.5 font-medium">
            {workflows ? <><Wrench className="size-4" /> Exact rule-based edits (no AI)</> : <><Bot className="size-4" /> AI Agent · {result.model ?? "LLM"}</>}
          </dd>
          <dd className="text-xs text-muted-foreground">
            {plural(s.files_changed, "file")} changed.{" "}
            {workflows
              ? "An edit is kept only if the file is still valid YAML and no new finding appears."
              : "Each file is scanned again: it must still parse, the smell must be gone and no new smell may appear."}
          </dd>
        </div>
        <div className="rounded-lg bg-muted/60 px-3 py-2.5">
          <dt className="text-xs font-semibold text-muted-foreground">Commit ready?</dt>
          <dd className="mt-0.5 font-medium">
            {ready ? "Yes: every changed file passed its checks" : s.files_changed ? `${plural(failed, "file")} failed a check` : "No file was changed"}
          </dd>
          <dd className="text-xs text-muted-foreground">
            {workflows ? "The workflows were not run; CI runs them on the pull request." : "Not proven by tests on the server: review the changes and let CI run on the pull request."}
          </dd>
        </div>
      </dl>
      {s.not_fixed > 0 && <p className="text-xs text-muted-foreground">{plural(s.not_fixed, "finding")} could not be fixed safely; the reason is listed with each one below.</p>}
      {result.recheck && (
        <p className="text-xs text-muted-foreground">
          Repository checked again with these changes: {plural(result.recheck.before.issues, "finding")} before → <span className="font-medium text-foreground">{result.recheck.after.issues}</span> after.
        </p>
      )}
      {result.usage && result.usage.calls > 0 && (
        <p className="text-xs text-muted-foreground">
          AI usage: {result.usage.total_tokens.toLocaleString()} tokens in {plural(result.usage.calls, "call")}{result.prompt_version && <> · prompt {result.prompt_version}</>}.
        </p>
      )}
      {owner && <CodeownersForm jobId={jobId} />}
    </Card>
  );
}

/** Step 3 of the workflow: confirm, then go to the pull request form. */
function ProceedForPr({ result, jobId }: { result: AutoFixResult; jobId: string }) {
  const [confirm, setConfirm] = useState(false);
  const navigate = useNavigate();
  const [, setPublishJob] = usePersistentJobId("publish");
  const s = result.summary;
  if (s.files_changed === 0) return null;
  return (
    <Card className="flex flex-col gap-3 border-primary/30 px-5 py-4 sm:flex-row sm:items-center">
      <div className="min-w-0 flex-1">
        <p className="text-sm font-semibold">Next: pull request</p>
        <p className="text-[13px] text-muted-foreground">
          {result.repository
            ? `Commit the ${plural(s.files_changed, "changed file")} to a new branch and raise a pull request. You will be asked for the details and to confirm again.`
            : "These fixes came from uploaded files, so there is no GitHub repository to push to. Download the fixed files instead."}
        </p>
      </div>
      <div className="flex shrink-0 flex-wrap gap-2">
        <a href={fixApi.downloadUrl(jobId)} className={buttonVariants({ variant: "secondary" })}>
          <Download /> Download fixed files
        </a>
        <Button onClick={() => setConfirm(true)} disabled={!result.repository}>
          <GitPullRequestArrow /> Proceed for PR
        </Button>
      </div>
      <ConfirmDialog
        open={confirm}
        title="Proceed to a pull request?"
        confirm="Yes, continue"
        onCancel={() => setConfirm(false)}
        onConfirm={() => { setPublishJob(null); navigate(`/publish?job=${jobId}`); }}
      >
        <p>
          You have reviewed the results: {plural(s.fixed, "finding")} fixed in {plural(s.files_changed, "file")}
          {s.not_fixed > 0 && `, ${s.not_fixed} not fixed`}.
        </p>
        <p>Next you enter the repository details. Nothing is pushed until you press Raise PR and confirm again.</p>
      </ConfirmDialog>
    </Card>
  );
}

function ProgressCard({ result, running, elapsed }: { result: AutoFixResult; running: boolean; elapsed: number | null }) {
  const s = result.summary;
  const workflows = result.kind === "guardrails";
  const handled = s.fixed + s.not_fixed;
  const pct = s.total ? Math.round((handled / s.total) * 100) : 100;
  return (
    <Card className="space-y-4 px-5 py-4">
      <div className="flex flex-wrap items-center gap-x-6 gap-y-2">
        <div className="flex items-center gap-2">
          {running ? <Spinner className="text-primary" /> : <ListChecks className="size-4 text-muted-foreground" />}
          <p className="text-sm font-semibold">
            {running ? (result.current ? <>Fixing <span className="font-mono">{result.current}</span></> : "Preparing…") : workflows ? "Workflow fixes finished" : "Fixing finished"}
          </p>
        </div>
        <div className="flex gap-4 text-[13px] sm:ml-auto">
          <Count label="Fixed" value={s.fixed} tone="success" />
          <Count label="Could not fix" value={s.not_fixed} tone="danger" />
          <Count label="Pending" value={s.pending} />
        </div>
      </div>
      <div>
        <div className="h-2 overflow-hidden rounded-full bg-muted" role="progressbar" aria-valuenow={pct} aria-valuemin={0} aria-valuemax={100}>
          <div className="h-full rounded-full bg-primary transition-[width] duration-500" style={{ width: `${pct}%` }} />
        </div>
        <p className="mt-1.5 text-xs text-muted-foreground">
          {handled} of {plural(s.total, "issue")} handled ({pct}%)
          {result.model && <> · model {result.model}</>}
          {elapsed != null && running && <> · {elapsed}s</>}
        </p>
      </div>
      <p className="flex items-start gap-2 text-xs text-muted-foreground">
        <ShieldCheck className="mt-px size-3.5 shrink-0" />
        {workflows ? (
          <>
            GitHub Actions workflows: exact edits, no AI. A change is kept only if the file is still valid YAML, the finding is gone and
            no new finding appears{result.timeout_minutes ? <> (job timeout: {result.timeout_minutes} minutes)</> : null}. The workflows
            have not been run, so review every change and let CI run on the pull request.
          </>
        ) : (
          <>
            Each fix is checked by re-scanning: the file must still parse, the smell must be gone, and no new smell may appear.
            It is not proven by tests, so review every change before committing.
          </>
        )}
      </p>
    </Card>
  );
}

function Count({ label, value, tone }: { label: string; value: number; tone?: "success" | "danger" }) {
  return (
    <span className="flex items-baseline gap-1.5">
      <span className={cn("text-lg font-semibold tabular-nums", tone === "success" && "text-success", tone === "danger" && value > 0 && "text-danger")}>{value}</span>
      <span className="text-muted-foreground">{label}</span>
    </span>
  );
}

const STATUS: Record<FixIssue["status"], { label: string; icon: React.ReactNode; tone: string }> = {
  pending: { label: "Waiting", icon: <CircleDashed className="size-4 text-muted-foreground" />, tone: "text-muted-foreground" },
  fixing: { label: "Fixing…", icon: <Spinner className="text-primary" />, tone: "text-primary" },
  fixed: { label: "Fixed", icon: <CircleCheck className="size-4 text-success" />, tone: "text-success" },
  not_fixed: { label: "Could not fix", icon: <CircleX className="size-4 text-danger" />, tone: "text-danger" },
};

function IssueList({ result, jobId }: { result: Pick<AutoFixResult, "issues" | "files" | "kind" | "done">; jobId: string }) {
  const byFile = useMemo(() => {
    const m = new Map<string, FixIssue[]>();
    for (const i of result.issues) m.set(i.file, [...(m.get(i.file) ?? []), i]);
    return m;
  }, [result.issues]);
  const fileInfo = new Map(result.files.map((f) => [f.path, f]));

  return (
    <Card className="overflow-hidden">
      <div className="border-b border-border px-5 py-3">
        <h2 className="text-sm font-semibold">Issues ({result.issues.length})</h2>
      </div>
      <div className="divide-y divide-border">
        {[...byFile.entries()].map(([path, issues]) => {
          const f = fileInfo.get(path);
          return (
            <div key={path} className="px-5 py-3">
              <div className="mb-2 flex flex-wrap items-center gap-2">
                <FileCode2 className="size-3.5 text-muted-foreground" />
                <span className="font-mono text-[13px] font-medium">{path}</span>
                {f && <FileBadge file={f} />}
                {f?.message && <span className="text-xs text-muted-foreground">· {f.message}</span>}
              </div>
              <ul className="space-y-1.5">
                {issues.map((i) => (
                  <li key={i.id} className="flex items-start gap-2.5 text-[13px]">
                    <span className="mt-0.5">{STATUS[i.status].icon}</span>
                    <div className="min-w-0 flex-1">
                      <div className="flex flex-wrap items-center gap-2">
                        <SeverityBadge severity={i.severity} />
                        <Link
                          to={i.rule_id.startsWith("GHA-") ? "/rules?tab=guardrails" : `/rules/${i.rule_id}`}
                          className="font-mono text-xs text-muted-foreground hover:text-foreground"
                        >
                          {i.rule_id}
                        </Link>
                        <span>{i.message}</span>
                        <span className="font-mono text-xs text-muted-foreground">line {i.line}</span>
                      </div>
                      {i.status === "not_fixed" && i.reason && <p className="mt-0.5 text-xs text-danger">{i.reason}</p>}
                      {i.status === "not_fixed" && i.rule_id === "GHA-018" && result.kind === "guardrails" && result.done && (
                        <CodeownersForm jobId={jobId} />
                      )}
                      {i.status === "fixed" && i.reason && (
                        <p className="mt-0.5 text-xs text-warning">Check: {i.reason}</p>
                      )}
                    </div>
                    <span className={cn("shrink-0 text-xs font-medium", STATUS[i.status].tone)}>{STATUS[i.status].label}</span>
                  </li>
                ))}
              </ul>
            </div>
          );
        })}
      </div>
    </Card>
  );
}

/** Name the code owner here and the CODEOWNERS entry is added to this fix, without running it again. */
function CodeownersForm({ jobId }: { jobId: string }) {
  const [owners, setOwners] = useState("");
  const [touched, setTouched] = useState(false);
  const qc = useQueryClient();
  const suggestion = useQuery({
    queryKey: ["codeowners-suggestion", jobId],
    queryFn: () => fixApi.codeownersSuggestion(jobId),
    staleTime: Infinity,
    retry: false,
  });
  const suggested = suggestion.data?.owner ?? null;
  useEffect(() => {
    if (suggested && !touched) setOwners(suggested);
  }, [suggested, touched]);
  const add = useMutation({
    mutationFn: () => fixApi.codeowners(jobId, owners.trim()),
    onSuccess: () => qc.invalidateQueries({ queryKey: ["job", jobId] }),
  });
  return (
    <form
      className="mt-2 flex flex-wrap items-center gap-2 rounded-md border border-border bg-muted/40 p-2.5"
      onSubmit={(e) => {
        e.preventDefault();
        if (owners.trim()) add.mutate();
      }}
    >
      <p className="w-full text-xs font-medium">
        Who should review changes to the workflows? Enter a GitHub user or team, then press Add code owner.
        {suggested && owners === suggested && (
          <span className="font-normal text-muted-foreground"> Suggested: {suggestion.data?.source}; change it if someone else should review.</span>
        )}
      </p>
      <input
        id="fix-page-codeowners"
        aria-label="Code owner"
        value={owners}
        onChange={(e) => {
          setTouched(true);
          setOwners(e.target.value);
        }}
        placeholder="@my-org/platform or @username"
        className={cn(inputClass, "h-8 w-full min-w-0 font-mono sm:w-64")}
      />
      <Button type="submit" size="sm" variant="secondary" disabled={!owners.trim() || add.isPending}>
        {add.isPending ? <Spinner /> : <ShieldCheck />} Add code owner
      </Button>
      {add.error && <p className="w-full text-xs text-danger">{add.error.message}</p>}
    </form>
  );
}

function FileBadge({ file }: { file: FileFix }) {
  const map: Record<FileFix["status"], [string, "success" | "warning" | "danger" | "outline"]> = {
    pending: ["Waiting", "outline"],
    fixing: [`Attempt ${file.attempts || 1}`, "outline"],
    fixed: ["Fixed", "success"],
    partial: ["Partly fixed", "warning"],
    failed: ["Not fixed", "danger"],
    skipped: ["Skipped", "danger"],
  };
  const [label, tone] = map[file.status];
  return <Badge tone={tone}>{label}</Badge>;
}

type ReviewTab = "diff" | "fixed" | "original";

function Review({ files }: { files: FileFix[] }) {
  const [selected, setSelected] = useState(files[0]?.path ?? "");
  const [tab, setTab] = useState<ReviewTab>("diff");
  const file = files.find((f) => f.path === selected) ?? files[0];
  if (!file) return null;
  return (
    <Card className="overflow-hidden">
      <div className="flex flex-wrap items-center justify-between gap-3 border-b border-border px-5 py-3">
        <div>
          <h2 className="text-sm font-semibold">Review changes</h2>
          <p className="text-[13px] text-muted-foreground">{plural(files.length, "changed file")}. Check each change before committing.</p>
        </div>
        <Segmented<ReviewTab>
          ariaLabel="View"
          value={tab}
          onChange={setTab}
          options={[
            { value: "diff", label: "Changes" },
            { value: "fixed", label: "Fixed file" },
            { value: "original", label: "Original" },
          ]}
        />
      </div>
      <div className="flex items-center gap-1 overflow-x-auto border-b border-border px-2 py-1.5">
        {files.map((f) => (
          <button
            key={f.path}
            onClick={() => setSelected(f.path)}
            className={cn(
              "flex shrink-0 cursor-pointer items-center gap-1.5 rounded-md px-2.5 py-1.5 font-mono text-xs transition-colors",
              file.path === f.path ? "bg-muted font-medium text-foreground" : "text-muted-foreground hover:text-foreground",
            )}
          >
            <FileCode2 className="size-3.5" />
            {f.path}
          </button>
        ))}
      </div>
      {tab === "diff" && <DiffView diff={file.diff} />}
      {tab === "fixed" && file.fixed && <CodeView code={file.fixed} lang={langForPath(file.path)} annotate={false} className="max-h-[600px]" />}
      {tab === "original" && <CodeView code={file.original} lang={langForPath(file.path)} annotate={false} className="max-h-[600px]" />}
    </Card>
  );
}

function ActivityLog({ log }: { log: { at: string; message: string }[] }) {
  if (!log.length) return null;
  return (
    <details className="rounded-xl border border-border bg-card">
      <summary className="cursor-pointer px-5 py-3 text-sm font-semibold">Activity ({log.length})</summary>
      <ol className="max-h-72 space-y-1 overflow-auto border-t border-border px-5 py-3 font-mono text-xs text-muted-foreground">
        {log.map((l, n) => (
          <li key={n}>
            <span className="text-muted-foreground/70">{new Date(l.at).toLocaleTimeString()}</span> {l.message}
          </li>
        ))}
      </ol>
    </details>
  );
}
