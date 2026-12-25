import { useMutation, useQuery } from "@tanstack/react-query";
import {
  CircleAlert,
  CircleCheck,
  CircleDashed,
  CircleX,
  ExternalLink,
  GitBranch,
  GitFork,
  GitPullRequestArrow,
  Hammer,
  KeyRound,
  RotateCcw,
  ShieldCheck,
  TriangleAlert,
} from "lucide-react";
import { useEffect, useState, type ReactNode } from "react";
import { Link, useNavigate, useSearchParams } from "react-router";
import { CopyButton } from "@/components/copy-button";
import { ConfirmDialog, FixSelectionDialog, WorkflowSteps } from "@/components/flow";
import { MarkdownDoc } from "@/components/markdown";
import { PageHeader } from "@/components/page-header";
import { ErrorBlock, LoadingBlock, Spinner } from "@/components/states";
import { Button, buttonVariants } from "@/components/ui/button";
import { Card } from "@/components/ui/card";
import { historyApi, prApi, type AutoFixResult, type FixSelection, type PrPlan, type PublishResult, type PublishStepStatus } from "@/lib/api";
import { useJob, usePersistentJobId } from "@/lib/use-job";
import { cn, plural } from "@/lib/utils";
import { FIX_JOB_KEY } from "./fix";

const PUBLISH_JOB_KEY = "publish";
const TOKEN_URL = "https://github.com/settings/tokens/new?scopes=repo&description=CloudCostGuard";

export default function PublishPage() {
  const [storedJob] = usePersistentJobId(FIX_JOB_KEY);
  const [params] = useSearchParams();
  const navigate = useNavigate();
  const fixJobId = params.get("job") ?? storedJob;
  const history = useQuery({ queryKey: ["history"], queryFn: historyApi.list, staleTime: 0, enabled: !!fixJobId,
    refetchInterval: (q) => q.state.data?.entries.some((e) => e.fixes.some((f) => ["running", "queued"].includes(f.status ?? ""))) ? 2000 : false });
  const [choice, setChoice] = useState<FixSelection>("both");
  const [approvedPair, setApprovedPair] = useState("");
  const [publishJobId, setPublishJobId] = usePersistentJobId(PUBLISH_JOB_KEY);
  const fixJob = useJob<AutoFixResult>(fixJobId);
  const publishJob = useJob<PublishResult>(publishJobId);

  const header = (
    <>
      <PageHeader
        title="Pull request"
        description="Enter where to push the fixes, then press Raise PR. Nothing happens on GitHub until you confirm. Nothing is ever merged."
      />
      <WorkflowSteps current={2} done={publishJob.data?.result?.pushed ? [2] : []} />
    </>
  );

  if (!fixJobId) return <div className="space-y-6">{header}<Empty /></div>;
  if (fixJob.isPending) return <div className="space-y-6">{header}<LoadingBlock /></div>;
  if (fixJob.error) return <div className="space-y-6">{header}<ErrorBlock error={fixJob.error} /></div>;

  const fix = fixJob.data?.result;
  if (!fix?.done || !fix.repository || fix.summary.files_changed === 0) return <div className="space-y-6">{header}<Empty fix={fix} /></div>;

  const entry = history.data?.entries.find((e) => e.fixes.some((f) => f.job_id === fixJobId));
  const kind = fix.kind === "guardrails" ? "guardrails" : "code";
  const other = entry?.fixes.findLast((f) => f.kind !== kind);
  const pair = other?.done && other.summary?.files_changed ? fixJobId + ":" + other.job_id : "";
  const primary = pair && choice !== "both" && choice !== kind ? other!.job_id : fixJobId;
  const additional = pair && choice === "both" ? other!.job_id : undefined;
  const publishFor = publishJob.data?.params?.fix_job_id === fixJobId ? publishJob.data : undefined;
  return (
    <div className="space-y-6">
      {header}
      {publishJobId && publishFor ? (
        <Progress additional={typeof publishFor.params.additional_fix_id === "string" ? publishFor.params.additional_fix_id : undefined} job={publishFor} fixJobId={fixJobId} onStartOver={() => setPublishJobId(null)} />
      ) : (
        history.isPending ? <LoadingBlock label="Checking available fixes…" /> : history.error ? <ErrorBlock error={history.error} /> :
        pair && approvedPair !== pair ? (
          <FixSelectionDialog purpose="pr" value={choice} onChange={setChoice} available={{ code: true, guardrails: true }}
            onConfirm={() => setApprovedPair(pair)} onCancel={() => navigate(`/fix?job=${fixJobId}`)} />
        ) : (
          <>
            {pair && <Button size="sm" variant="secondary" onClick={() => setApprovedPair("")}>Change PR selection</Button>}
            <Wizard key={primary + (additional ?? "")} fixJobId={primary} additional={additional} scanId={entry?.id} fix={fix}
              onStarted={(id) => { setPublishJobId(id); navigate(`/publish?job=${primary}`, { replace: true }); }} />
          </>
        )
      )}
    </div>
  );
}

function Empty({ fix }: { fix?: AutoFixResult | null }) {
  const text = !fix
    ? "Scan a GitHub repository and fix its findings first."
    : !fix.repository
      ? "These fixes came from uploaded or pasted files, so there is no repository to push to. Download the fixed files from the Fix page, or scan the repository by its GitHub URL."
      : "The fix step did not change any files, so there is nothing to commit.";
  return (
    <Card className="flex flex-col items-center gap-3 px-6 py-14 text-center">
      <GitPullRequestArrow className="size-6 text-muted-foreground" />
      <p className="max-w-md text-[13px] text-muted-foreground">{text}</p>
      <Link to="/fix" className={buttonVariants({ size: "sm", variant: "secondary" })}><Hammer /> Go to Fix</Link>
    </Card>
  );
}

// ---------- form: connect → details → approve ----------

function Wizard({ fixJobId, fix, additional, scanId, onStarted }: { additional?: string; scanId?: string; fixJobId: string; fix: AutoFixResult; onStarted: (id: string) => void }) {
  const repo = fix.repository!;
  const config = useQuery({ queryKey: ["pr-config"], queryFn: prApi.config });
  const [token, setToken] = useState(""); // kept in memory only, never stored
  const [forkUrl, setForkUrl] = useState("");
  const [plan, setPlan] = useState<PrPlan | null>(null);
  const [branch, setBranch] = useState("");
  const [baseBranch, setBaseBranch] = useState("");
  const [commitMessage, setCommitMessage] = useState("");
  const [prTitle, setPrTitle] = useState("");
  const [prBody, setPrBody] = useState("");
  const [createPr, setCreatePr] = useState(true);
  const [confirm, setConfirm] = useState(false);

  const check = useMutation({
    mutationFn: () => prApi.prepare({ fix_job_id: fixJobId, additional_fix_id: additional, scan_id: scanId, token: token.trim() || undefined, fork_url: forkUrl.trim() || undefined }),
    onSuccess: (p) => {
      setPlan(p);
      if (p.ready && "branch" in p.suggested) {
        setBranch(p.suggested.branch);
        setBaseBranch(p.base_branch ?? "main");
        setCommitMessage(p.suggested.commit_message);
        setPrTitle(p.suggested.pr_title);
        setPrBody(p.suggested.pr_body);
      }
    },
  });
  const start = useMutation({
    mutationFn: () =>
      prApi.publish({
        fix_job_id: fixJobId, additional_fix_id: additional, scan_id: scanId, token: token.trim() || undefined, fork_url: forkUrl.trim() || undefined, approved: true, selection_digest: plan?.selection_digest,
        base_branch: baseBranch, branch, commit_message: commitMessage, pr_title: prTitle, pr_body: prBody, create_pr: createPr,
      }),
    onSuccess: (job) => onStarted(job.id),
  });

  // Inputs that change where we push invalidate the access check.
  useEffect(() => setPlan(null), [token, forkUrl]);
  const ready = !!plan?.ready;
  const canPublish = ready && branch.trim() && commitMessage.trim() && prTitle.trim() && !start.isPending;

  return (
    <div className="space-y-5">
      <Step n={1} title="Connect to GitHub" done={ready}>
        <p className="text-[13px] text-muted-foreground">
          Fixes for <span className="font-mono font-medium text-foreground">{repo.owner}/{repo.repo}</span> at commit{" "}
          <span className="font-mono">{repo.commit}</span>.
        </p>
        <Field label="Your fork's URL" hint={repo.fork
          ? "The scanned repository is already a fork; leave this empty to push to it."
          : <>To raise a Pull Request on someone else&apos;s repository, <span className="font-medium">fork it on GitHub</span> and enter your fork here. Leave empty if you own <span className="font-mono">{repo.owner}/{repo.repo}</span> (the Pull Request is then opened inside it).</>}>
          <input value={forkUrl} onChange={(e) => setForkUrl(e.target.value)} placeholder="https://github.com/your-name/repo" spellCheck={false} className={inputClass} />
        </Field>
        <Field label="GitHub token" hint={<>
          A token that can push to the repository: a <a href={TOKEN_URL} target="_blank" rel="noreferrer" className="underline">classic token with the <span className="font-mono">repo</span> scope</a> works for both your own repositories and forks.
          {config.data?.server_token && " Leave empty to use the server's GITHUB_TOKEN."} It is used for this request only and never saved.
        </>}>
          <input value={token} onChange={(e) => setToken(e.target.value)} type="password" autoComplete="off" placeholder={config.data?.server_token ? "Using the server's GITHUB_TOKEN" : "ghp_…"} className={inputClass} />
        </Field>
        <div className="flex flex-wrap items-center gap-3">
          <Button size="sm" variant={ready ? "secondary" : "primary"} onClick={() => check.mutate()} disabled={check.isPending || (!token.trim() && !config.data?.server_token)}>
            {check.isPending ? <Spinner /> : <KeyRound />} {ready ? "Check again" : "Check access"}
          </Button>
          {check.error && <p className="text-xs text-danger">{check.error.message}</p>}
        </div>
        {plan && <PlanSummary plan={plan} />}
      </Step>

      <Step n={2} title="Pull request details" disabled={!ready}>
        <div className="grid gap-4 sm:grid-cols-2">
          <Field label="New branch" hint="Created for this change; it must not exist yet.">
            <input value={branch} onChange={(e) => setBranch(e.target.value)} spellCheck={false} className={cn(inputClass, "font-mono")} disabled={!ready} />
          </Field>
          <Field label={`Target branch${plan?.base_repo ? ` in ${plan.base_repo}` : ""}`} hint="The branch the Pull Request merges into.">
            <input value={baseBranch} onChange={(e) => setBaseBranch(e.target.value)} spellCheck={false} className={cn(inputClass, "font-mono")} disabled={!ready} />
          </Field>
        </div>
        <Field label="Commit message" hint="Generated from the fixes; edit it as you like.">
          <textarea value={commitMessage} onChange={(e) => setCommitMessage(e.target.value)} rows={6} className={cn(areaClass, "font-mono text-[12.5px]")} disabled={!ready} />
        </Field>
        <Field label="Pull Request title">
          <input value={prTitle} onChange={(e) => setPrTitle(e.target.value)} className={inputClass} disabled={!ready} />
        </Field>
        <Field label="Pull Request description" hint="Markdown.">
          <textarea value={prBody} onChange={(e) => setPrBody(e.target.value)} rows={9} className={cn(areaClass, "font-mono text-[12.5px]")} disabled={!ready} />
        </Field>
        <label className="flex items-center gap-2 text-[13px]">
          <input type="checkbox" checked={createPr} onChange={(e) => setCreatePr(e.target.checked)} disabled={!ready} className="size-4 accent-[var(--primary)]" />
          Create the Pull Request automatically (otherwise you get a link and steps to create it yourself)
        </label>
      </Step>

      <div className="flex flex-wrap items-center gap-3">
        <Button onClick={() => setConfirm(true)} disabled={!canPublish}>
          {start.isPending ? <Spinner /> : <GitPullRequestArrow />} Raise PR
        </Button>
        <Link to={`/fix?job=${fixJobId}`} className={buttonVariants({ variant: "ghost", size: "sm" })}>Back to the results</Link>
        {!ready && <p className="text-xs text-muted-foreground">Check access first.</p>}
      </div>

      <ConfirmDialog
        open={confirm && !!plan}
        title="Raise the pull request?"
        confirm="Yes, raise PR"
        pending={start.isPending}
        error={start.error?.message}
        onCancel={() => setConfirm(false)}
        onConfirm={() => start.mutate()}
      >
        {plan && (
          <ol className="list-decimal space-y-1 pl-5">
            <li>Commit {plural(plan.files.length, "file")} on a new branch <span className="font-mono text-foreground">{branch}</span></li>
            <li className="max-h-32 overflow-auto break-all font-mono text-xs">{plan.files.join(", ")}</li>
            <li>Push it to <span className="font-mono text-foreground">{plan.head_repo}</span></li>
            <li>{createPr ? "Open a pull request" : "Give you a link to open a pull request"} into <span className="font-mono text-foreground">{plan.base_repo}:{baseBranch}</span></li>
          </ol>
        )}
        <p>No existing branch is changed and nothing is merged.</p>
      </ConfirmDialog>
    </div>
  );
}

function PlanSummary({ plan }: { plan: PrPlan }) {
  return (
    <div className="space-y-2">
      {plan.errors.map((e) => (
        <Notice key={e} tone="danger" icon={<CircleX className="size-4 text-danger" />}>{e}</Notice>
      ))}
      {plan.ready && (
        <Notice tone="success" icon={<ShieldCheck className="size-4 text-success" />}>
          Signed in as <span className="font-semibold">{plan.user}</span>
          {plan.token_scopes != null && <> (scopes: <span className="font-mono">{plan.token_scopes || "none"}</span>)</>}. Can push to{" "}
          <span className="font-mono font-semibold">{plan.head_repo}</span>
          {plan.mode === "fork"
            ? <> (your fork) and open a Pull Request into <span className="font-mono font-semibold">{plan.base_repo}</span>.</>
            : <>; the Pull Request is opened inside this repository.</>}
        </Notice>
      )}
      {plan.warnings.map((w) => (
        <Notice key={w} tone="warning" icon={<TriangleAlert className="size-4 text-warning" />}>{w}</Notice>
      ))}
    </div>
  );
}

// ---------- progress and result ----------

const STEP_ICON: Record<PublishStepStatus, ReactNode> = {
  pending: <CircleDashed className="size-4 text-muted-foreground" />,
  running: <Spinner className="text-primary" />,
  done: <CircleCheck className="size-4 text-success" />,
  failed: <CircleX className="size-4 text-danger" />,
  manual: <CircleAlert className="size-4 text-warning" />,
  skipped: <CircleAlert className="size-4 text-muted-foreground" />,
};

function Progress({
  additional,
  job,
  fixJobId,
  onStartOver,
}: {
  additional?: string;
  job: { id?: string; status: string; error: string | null; result?: PublishResult | null };
  fixJobId: string;
  onStartOver: () => void;
}) {
  const r = job.result;
  const running = job.status === "queued" || job.status === "running";
  const success = !running && !!r?.pushed && !r.error;
  // Add the pull request to the scan's History entry once.
  useEffect(() => {
    if (!success || !r) return;
    const key = `ccg-pr-recorded-${fixJobId}-${r.branch}`;
    if (sessionStorage.getItem(key)) return;
    sessionStorage.setItem(key, "1");
    historyApi
      .list()
      .then(({ entries }) => {
        const entry = entries.find((e) => e.fixes.some((f) => f.job_id === fixJobId));
        if (entry)
          return historyApi.patch(entry.id, {
            pr: { url: r.pr_url ?? r.manual?.compare_url ?? null, title: r.pr_title ?? r.manual?.title ?? null, branch: r.branch, fix_job_id: fixJobId, additional_fix_id: additional },
          });
      })
      .catch(() => {});
  }, [success, r, fixJobId, additional]);

  return (
    <div className="space-y-5">
      {success && r && (
        <div className="space-y-4 rounded-xl border border-success-border bg-success-soft px-5 py-5">
          <div className="flex items-center gap-3">
            <span className="grid size-10 shrink-0 place-items-center rounded-full bg-success text-white">
              <CircleCheck className="size-6" />
            </span>
            <div>
              <p className="text-[17px] font-semibold">{r.pr_url ? "Pull request raised" : "Branch pushed"}</p>
              <p className="text-[13px] text-muted-foreground">{r.message}</p>
            </div>
          </div>
          {r.pr_url && (
            <a href={r.pr_url} target="_blank" rel="noreferrer" className="flex items-center gap-2 break-all rounded-lg border border-success-border bg-card px-3 py-2 font-mono text-[13px] font-semibold text-primary hover:underline">
              <GitPullRequestArrow className="size-4 shrink-0" /> {r.pr_url}
            </a>
          )}
          <dl className="grid gap-x-4 gap-y-1 text-[13px] sm:grid-cols-[auto_1fr]">
            {r.pr_title && <><dt className="text-muted-foreground">Title</dt><dd className="font-medium">{r.pr_title}</dd></>}
            <dt className="text-muted-foreground">Branch</dt>
            <dd className="font-mono">{r.head_repo}:{r.branch} → {r.base_repo}:{r.base_branch}</dd>
            <dt className="text-muted-foreground">Files</dt>
            <dd className="font-mono text-xs">{r.files.join(", ")}</dd>
          </dl>
          {r.pr_body && (
            <details className="rounded-lg border border-border bg-card">
              <summary className="cursor-pointer px-3 py-2 text-[13px] font-medium">Description</summary>
              <div className="border-t border-border px-3 py-2 text-[13px]"><MarkdownDoc>{r.pr_body}</MarkdownDoc></div>
            </details>
          )}
          <div className="flex flex-wrap gap-2">
            {r.pr_url && <a href={r.pr_url} target="_blank" rel="noreferrer" className={buttonVariants({ size: "sm" })}><ExternalLink /> Open pull request</a>}
            {r.branch_url && <a href={r.branch_url} target="_blank" rel="noreferrer" className={buttonVariants({ variant: "secondary", size: "sm" })}><GitBranch /> View branch</a>}
            {r.commit_url && <a href={r.commit_url} target="_blank" rel="noreferrer" className={buttonVariants({ variant: "secondary", size: "sm" })}><ExternalLink /> View commit</a>}
            <Link to="/history" className={buttonVariants({ variant: "ghost", size: "sm" })}>See it in History</Link>
          </div>
        </div>
      )}

      <Card className="px-5 py-4">
        <div className="mb-3 flex items-center gap-2">
          {running ? <Spinner className="text-primary" /> : <GitBranch className="size-4 text-muted-foreground" />}
          <h2 className="text-sm font-semibold">{running ? "Raising the pull request…" : "Steps"}</h2>
        </div>
        {r ? (
          <ol className="space-y-2">
            {r.steps.map((s) => (
              <li key={s.id} className="flex items-start gap-2.5 text-[13px]">
                <span className="mt-0.5">{STEP_ICON[s.status]}</span>
                <div>
                  <p className={cn(s.status === "pending" && "text-muted-foreground")}>{s.label}</p>
                  {s.detail && <p className={cn("text-xs", s.status === "failed" ? "text-danger" : "text-muted-foreground")}>{s.detail}</p>}
                </div>
              </li>
            ))}
          </ol>
        ) : (
          <LoadingBlock label="Starting…" />
        )}
      </Card>

      {!running && r?.manual && <ManualPr manual={r.manual} message={r.pr_message} />}

      {!running && (job.status === "failed" || r?.error) && (
        <Notice tone="danger" icon={<CircleX className="size-4 text-danger" />}>
          <span className="font-semibold">Stopped.</span> {r?.error ?? job.error}
          {!r?.pushed && " Nothing was pushed."}
        </Notice>
      )}

      {!running && !success && (
        <Button variant="secondary" size="sm" onClick={onStartOver}><RotateCcw /> Back to the form</Button>
      )}
    </div>
  );
}

function ManualPr({ manual, message }: { manual: NonNullable<PublishResult["manual"]>; message: string | null }) {
  return (
    <Card className="space-y-4 px-5 py-4">
      <div>
        <p className="flex items-center gap-2 text-[15px] font-semibold"><GitFork className="size-4 text-warning" /> {message}</p>
        {manual.reason && <p className="mt-1 text-xs text-muted-foreground">Automatic creation was not possible: {manual.reason}</p>}
      </div>
      <ol className="list-decimal space-y-1 pl-5 text-[13px]">
        {manual.steps.map((s) => <li key={s}>{s}</li>)}
      </ol>
      <div className="flex flex-wrap gap-2">
        <a href={manual.compare_url} target="_blank" rel="noreferrer" className={buttonVariants({ size: "sm" })}><GitPullRequestArrow /> Open the Pull Request page</a>
        <a href={manual.repository_url} target="_blank" rel="noreferrer" className={buttonVariants({ variant: "secondary", size: "sm" })}><ExternalLink /> Repository</a>
      </div>
      <dl className="grid gap-x-4 gap-y-1 text-[13px] sm:grid-cols-[auto_1fr]">
        <dt className="text-muted-foreground">Base</dt><dd className="font-mono">{manual.base}</dd>
        <dt className="text-muted-foreground">Compare</dt><dd className="font-mono">{manual.head}</dd>
      </dl>
      <CopyField label="Title" text={manual.title} />
      <CopyField label="Description" text={manual.body} multiline />
    </Card>
  );
}

// ---------- small pieces ----------

const inputClass = "h-9 w-full rounded-lg border border-input bg-card px-3 text-[13px] outline-none focus-visible:ring-2 focus-visible:ring-ring disabled:opacity-50";
const areaClass = "w-full resize-y rounded-lg border border-input bg-card p-3 leading-relaxed outline-none focus-visible:ring-2 focus-visible:ring-ring disabled:opacity-50";

function Step({ n, title, children, disabled, done }: { n: number; title: string; children: ReactNode; disabled?: boolean; done?: boolean }) {
  return (
    <Card className={cn("space-y-4 px-5 py-4", disabled && "opacity-60")}>
      <h2 className="flex items-center gap-2 text-sm font-semibold">
        <span className={cn("grid size-6 place-items-center rounded-full text-xs", done ? "bg-success text-white" : "bg-muted text-muted-foreground")}>
          {done ? <CircleCheck className="size-3.5" /> : n}
        </span>
        {title}
      </h2>
      {children}
    </Card>
  );
}

function Field({ label, hint, children }: { label: string; hint?: ReactNode; children: ReactNode }) {
  return (
    <label className="flex flex-col gap-1.5">
      <span className="text-xs font-medium text-muted-foreground">{label}</span>
      {children}
      {hint && <span className="text-xs text-muted-foreground">{hint}</span>}
    </label>
  );
}

function Notice({ tone, icon, children }: { tone: "danger" | "warning" | "success"; icon: ReactNode; children: ReactNode }) {
  const cls = { danger: "border-danger-border bg-danger-soft", warning: "border-warning-border bg-warning-soft", success: "border-success-border bg-success-soft" }[tone];
  return (
    <div className={cn("flex items-start gap-2 rounded-lg border px-3 py-2.5 text-[13px]", cls)}>
      <span className="mt-0.5 shrink-0">{icon}</span>
      <div>{children}</div>
    </div>
  );
}

function CopyField({ label, text, multiline }: { label: string; text: string; multiline?: boolean }) {
  return (
    <div>
      <div className="mb-1 flex items-center justify-between">
        <span className="text-xs font-medium text-muted-foreground">{label}</span>
        <CopyButton text={text} />
      </div>
      <pre className={cn("overflow-auto rounded-lg border border-border bg-code-bg p-3 font-mono text-[12.5px] whitespace-pre-wrap", multiline && "max-h-60")}>{text}</pre>
    </div>
  );
}
