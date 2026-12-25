/**
 * The GitHub Actions guardrail rules, shown like the cloud cost rules: a grid
 * of simple cards (grouped by what they protect) and a detail page per rule
 * with a risky and a safe example. The rule text (why / fix / references) comes
 * from the server (cloudsmell_polyglot/workflow_audit.py); the plain-language
 * line and the examples below are for reading only.
 */
import { useQuery } from "@tanstack/react-query";
import { ArrowLeft, Bot, ChevronRight, CircleCheck, CircleX, Clock, KeyRound, Lightbulb, Microscope, PackageCheck, ShieldAlert, Users, Wrench } from "lucide-react";
import type { ReactNode } from "react";
import { Link, useParams } from "react-router";
import { CodeView } from "@/components/code-view";
import { PageHeader } from "@/components/page-header";
import { SeverityBadge } from "@/components/severity";
import { ErrorBlock, LoadingBlock } from "@/components/states";
import { Badge } from "@/components/ui/badge";
import { Card } from "@/components/ui/card";
import { AUTO_FIXED, DocLinks } from "@/components/workflow-audit";
import { benchApi, type GuardrailRule } from "@/lib/api";
import { cn } from "@/lib/utils";

const SHA = "11bd71901bbe5b1630ceea73d27597364c9af683";

/** One plain sentence per rule, and a short risky / safe example. */
const SIMPLE: Record<string, { simple: string; bad: string; good: string }> = {
  "GHA-001": {
    simple: "Lock every action to an exact version, so nobody can swap its code without you knowing.",
    bad: "- uses: actions/checkout@v4",
    good: `- uses: actions/checkout@${SHA} # v4.2.2`,
  },
  "GHA-002": {
    simple: "Give the workflow's token only the access it needs, read-only by default.",
    bad: "on: push\njobs:\n  build: ...   # no permissions: full default access",
    good: "on: push\npermissions:\n  contents: read\njobs:\n  build: ...",
  },
  "GHA-003": {
    simple: "Don't run fork pull requests with your secrets and a write token.",
    bad: "on: pull_request_target",
    good: "on: pull_request",
  },
  "GHA-004": {
    simple: "Never paste a PR title, branch name or comment straight into a shell script.",
    bad: '- run: echo "${{ github.event.pull_request.title }}"',
    good: '- run: echo "$TITLE"\n  env:\n    TITLE: ${{ github.event.pull_request.title }}',
  },
  "GHA-005": {
    simple: "Don't leave the GitHub token on disk for every later step to read.",
    bad: `- uses: actions/checkout@${SHA}`,
    good: `- uses: actions/checkout@${SHA}\n  with:\n    persist-credentials: false`,
  },
  "GHA-006": {
    simple: "Give every job a time limit, so a stuck job doesn't burn paid minutes for hours.",
    bad: "build:\n  runs-on: ubuntu-latest\n  steps: ...",
    good: "build:\n  runs-on: ubuntu-latest\n  timeout-minutes: 30\n  steps: ...",
  },
  "GHA-007": {
    simple: "Never write a password, key or token in a workflow file; use GitHub secrets.",
    bad: "env:\n  AWS_ACCESS_KEY_ID: AKIAIOSFODNN7EXAMPLE",
    good: "env:\n  AWS_ACCESS_KEY_ID: ${{ secrets.AWS_ACCESS_KEY_ID }}",
  },
  "GHA-008": {
    simple: "Don't run a script straight from the internet without checking it first.",
    bad: "- run: curl -sSL https://example.com/install.sh | bash",
    good: "- run: |\n    curl -sSLo install.sh https://example.com/v1.2.0/install.sh\n    sha256sum -c install.sh.sha256\n    bash install.sh",
  },
  "GHA-009": {
    simple: "Lock Docker images to an exact digest, not a tag that can change.",
    bad: "container: node:20",
    good: "container: node@sha256:<digest>",
  },
  "GHA-010": {
    simple: "Don't let pull requests run on your own (self-hosted) machines.",
    bad: "on: pull_request\njobs:\n  test:\n    runs-on: [self-hosted, linux]",
    good: "on: pull_request\njobs:\n  test:\n    runs-on: ubuntu-latest",
  },
  "GHA-011": {
    simple: "Be careful with triggers anyone can fire (comments, other workflows): they run with your secrets.",
    bad: "on: issue_comment",
    good: "on: pull_request   # or check who commented before doing anything privileged",
  },
  "GHA-012": {
    simple: "Keep GitHub's old, unsafe set-env / add-path commands switched off.",
    bad: "env:\n  ACTIONS_ALLOW_UNSECURE_COMMANDS: true",
    good: '- run: echo "NAME=value" >> "$GITHUB_ENV"',
  },
  "GHA-013": {
    simple: "Pass a reusable workflow only the secrets it needs, not all of them.",
    bad: "deploy:\n  uses: org/repo/.github/workflows/deploy.yml@<sha>\n  secrets: inherit",
    good: "deploy:\n  uses: org/repo/.github/workflows/deploy.yml@<sha>\n  secrets:\n    TOKEN: ${{ secrets.DEPLOY_TOKEN }}",
  },
  "GHA-014": {
    simple: "Never check out and run pull request code in a workflow that has your secrets.",
    bad: `on: pull_request_target\n...\n- uses: actions/checkout@${SHA}\n  with:\n    ref: \${{ github.event.pull_request.head.sha }}`,
    good: `on: pull_request\n...\n- uses: actions/checkout@${SHA}`,
  },
  "GHA-015": {
    simple: "Upgrade old action versions that no longer get security fixes.",
    bad: "- uses: actions/upload-artifact@v3",
    good: `- uses: actions/upload-artifact@<sha> # v4`,
  },
  "GHA-016": {
    simple: "Give the cloud-login (OIDC) permission only to the job that deploys.",
    bad: "permissions:\n  id-token: write   # whole workflow",
    good: "jobs:\n  deploy:\n    permissions:\n      id-token: write   # this job only",
  },
  "GHA-017": {
    simple: "Turn on Dependabot so pinned actions get security updates.",
    bad: "# no .github/dependabot.yml",
    good: '# .github/dependabot.yml\nversion: 2\nupdates:\n  - package-ecosystem: "github-actions"\n    directory: "/"\n    schedule:\n      interval: "weekly"',
  },
  "GHA-018": {
    simple: "Make sure someone you trust reviews every change to your workflows.",
    bad: "# no CODEOWNERS entry for workflows",
    good: "# .github/CODEOWNERS\n/.github/workflows/ @my-org/platform",
  },
};

/** What each group of rules protects, in plain words. */
const GROUPS: { title: string; text: string; icon: ReactNode; tone: string; rules: string[] }[] = [
  {
    title: "Untrusted code & input",
    text: "Stop strangers' pull requests and comments from running commands with your secrets.",
    icon: <ShieldAlert />,
    tone: "bg-danger-soft text-danger",
    rules: ["GHA-003", "GHA-004", "GHA-014", "GHA-011", "GHA-010", "GHA-012"],
  },
  {
    title: "Tokens & secrets",
    text: "Keep keys and tokens out of files and give them the least access possible.",
    icon: <KeyRound />,
    tone: "bg-warning-soft text-warning",
    rules: ["GHA-007", "GHA-002", "GHA-005", "GHA-013", "GHA-016"],
  },
  {
    title: "Third-party code",
    text: "Know exactly which actions, images and scripts run, and keep them updated.",
    icon: <PackageCheck />,
    tone: "bg-primary-soft text-primary",
    rules: ["GHA-001", "GHA-015", "GHA-009", "GHA-008", "GHA-017"],
  },
  {
    title: "Cost & review",
    text: "Stop runaway jobs from wasting paid minutes, and make workflow changes reviewed.",
    icon: <Clock />,
    tone: "bg-success-soft text-success",
    rules: ["GHA-006", "GHA-018"],
  },
];

const simpleOf = (id: string) => SIMPLE[id];

/** The grid of guardrail rules, grouped, like the cloud cost rules. */
export function GuardrailRulesGrid({ rules }: { rules: GuardrailRule[] }) {
  const byId = new Map(rules.map((r) => [r.id, r]));
  const listed = new Set(GROUPS.flatMap((g) => g.rules));
  const other = rules.filter((r) => !listed.has(r.id));
  const groups = [...GROUPS, ...(other.length ? [{ title: "Other", text: "", icon: <ShieldAlert />, tone: "bg-muted text-muted-foreground", rules: other.map((r) => r.id) }] : [])];
  return (
    <div className="space-y-7">
      {groups.map((g) => {
        const items = g.rules.map((id) => byId.get(id)).filter((r): r is GuardrailRule => !!r);
        if (!items.length) return null;
        return (
          <section key={g.title}>
            <div className="mb-3 flex items-center gap-3">
              <div className={cn("grid size-8 shrink-0 place-items-center rounded-lg [&_svg]:size-4", g.tone)}>{g.icon}</div>
              <div>
                <h2 className="flex items-center gap-2 text-sm font-semibold">
                  {g.title} <span className="rounded-full bg-muted px-2 py-0.5 text-xs font-medium text-muted-foreground">{items.length}</span>
                </h2>
                {g.text && <p className="text-xs text-muted-foreground">{g.text}</p>}
              </div>
            </div>
            <div className="grid gap-3 md:grid-cols-2 xl:grid-cols-3">
              {items.map((r) => <GuardrailRuleCard key={r.id} rule={r} />)}
            </div>
          </section>
        );
      })}
    </div>
  );
}

function GuardrailRuleCard({ rule }: { rule: GuardrailRule }) {
  const auto = AUTO_FIXED.has(rule.id);
  return (
    <Link to={`/rules/${rule.id}`} className="group block rounded-xl focus-visible:ring-2 focus-visible:ring-ring focus-visible:outline-none">
      <Card
        className={cn(
          "relative flex h-full flex-col overflow-hidden p-5 transition-all group-hover:-translate-y-0.5 group-hover:border-primary/40 group-hover:shadow-sm",
        )}
      >
        <span className={cn("absolute inset-y-0 left-0 w-1", rule.severity === "error" ? "bg-danger" : "bg-warning")} aria-hidden />
        <div className="flex items-center justify-between gap-2">
          <code className="font-mono text-xs font-semibold text-muted-foreground">{rule.id}</code>
          <SeverityBadge severity={rule.severity} />
        </div>
        <h3 className="mt-2 text-[15px] font-semibold tracking-tight">{rule.title}</h3>
        <p className="mt-1.5 line-clamp-3 flex-1 text-[13px] leading-relaxed text-muted-foreground">{simpleOf(rule.id)?.simple ?? rule.why}</p>
        <div className="mt-4 flex items-center justify-between gap-2 text-xs text-muted-foreground">
          <span className="flex flex-wrap items-center gap-1.5">
            <Badge tone="outline">{rule.scope === "repository" ? "Repository" : "Workflow"}</Badge>
            {auto ? (
              <Badge tone="primary"><Wrench /> Auto-fix</Badge>
            ) : (
              <Badge tone="outline">Manual fix</Badge>
            )}
          </span>
          <span className="flex items-center gap-0.5 font-medium text-primary">
            Details <ChevronRight className="size-3.5 transition-transform group-hover:translate-x-0.5" />
          </span>
        </div>
      </Card>
    </Link>
  );
}

/** Three numbers at the top of the guardrails tab. */
export function GuardrailStats({ rules }: { rules: GuardrailRule[] }) {
  const errors = rules.filter((r) => r.severity === "error").length;
  const auto = rules.filter((r) => AUTO_FIXED.has(r.id)).length;
  const items = [
    { value: rules.length, label: "rules checked", tone: "text-foreground" },
    { value: errors, label: "errors fail the check", tone: "text-danger" },
    { value: rules.length - errors, label: "warnings are reported", tone: "text-warning" },
    { value: auto, label: "fixed automatically", tone: "text-primary" },
  ];
  return (
    <div className="grid grid-cols-2 gap-3 lg:grid-cols-4">
      {items.map((it) => (
        <Card key={it.label} className="px-4 py-3.5">
          <p className={cn("text-2xl font-semibold tabular-nums tracking-tight", it.tone)}>{it.value}</p>
          <p className="text-xs text-muted-foreground">{it.label}</p>
        </Card>
      ))}
    </div>
  );
}

// ---------------------------------------------------------------- detail page

export function GuardrailRuleDetail() {
  const { id = "" } = useParams();
  const { data, isPending, error } = useQuery({ queryKey: ["guardrails"], queryFn: benchApi.guardrails });
  const back = (
    <Link to="/rules?tab=guardrails" className="inline-flex items-center gap-1.5 text-[13px] text-muted-foreground hover:text-foreground">
      <ArrowLeft className="size-3.5" /> All guardrail rules
    </Link>
  );
  if (isPending) return <LoadingBlock label="Loading rule…" />;
  if (error) return <ErrorBlock error={error} />;
  const rule = data.workflow_security.rules.find((r) => r.id === id.toUpperCase());
  if (!rule) return <ErrorBlock error={new Error(`No guardrail rule ${id}`)} action={back} />;
  const s = simpleOf(rule.id);
  const auto = AUTO_FIXED.has(rule.id);
  return (
    <div className="space-y-6">
      {back}
      <PageHeader
        eyebrow={
          <div className="flex flex-wrap items-center gap-2">
            <code className="font-mono text-xs font-semibold text-muted-foreground">{rule.id}</code>
            <SeverityBadge severity={rule.severity} />
            <Badge tone="outline">{rule.scope === "repository" ? "Repository" : "Workflow"} rule</Badge>
            {auto ? <Badge tone="primary"><Wrench /> Auto-fix</Badge> : <Badge tone="outline">Manual fix</Badge>}
          </div>
        }
        title={rule.title}
        description={s?.simple ?? rule.why}
      />

      <div className="grid gap-5 lg:grid-cols-[minmax(0,1fr)_320px]">
        <div className="min-w-0 space-y-5">
          {s && (
            <div className="grid gap-4 2xl:grid-cols-2">
              <Example kind="bad" code={s.bad} />
              <Example kind="good" code={s.good} />
            </div>
          )}
          <Card className="p-5">
            <p className="flex items-center gap-2 text-sm font-semibold [&_svg]:size-4 [&_svg]:text-muted-foreground">
              <Microscope /> Why it matters
            </p>
            <p className="mt-2.5 text-[13px] leading-relaxed text-muted-foreground">{rule.why}</p>
          </Card>
          <Card className="p-5">
            <p className="text-sm font-semibold">Official references</p>
            <div className="mt-2.5"><DocLinks docs={rule.docs} /></div>
          </Card>
        </div>

        <aside className="space-y-4">
          <Card className="border-primary/30 bg-primary-soft/50 p-4">
            <p className="flex items-center gap-2 text-sm font-semibold text-primary">
              <Lightbulb className="size-4" /> How to fix
            </p>
            <p className="mt-2 text-[13px] leading-relaxed">{rule.fix}</p>
          </Card>
          <Card className="p-4">
            <p className="flex items-center gap-2 text-sm font-semibold">
              {auto ? <Bot className="size-4 text-primary" /> : <Users className="size-4 text-muted-foreground" />}
              {auto ? "Fixed for you" : "Needs your decision"}
            </p>
            <p className="mt-2 text-[13px] leading-relaxed text-muted-foreground">
              {auto
                ? "After a scan, Fix workflows makes this change with an exact edit (no AI), checks every rule again and shows it to you before anything is committed."
                : "There is no single safe change for this one, so it is reported with the fix to make by hand."}
            </p>
          </Card>
          <Card className="p-4">
            <p className="text-sm font-semibold">What happens when it is found</p>
            <p className="mt-2 text-[13px] leading-relaxed text-muted-foreground">
              {rule.severity === "error"
                ? "It is an error: the pull request check fails until it is fixed or waived."
                : "It is a warning: it is reported, but the check still passes."}
            </p>
          </Card>
          <Link
            to="/scan"
            className="flex items-center justify-between rounded-xl border border-border bg-card px-4 py-3 text-[13px] font-medium hover:bg-muted"
          >
            Scan a repository for {rule.id} <ChevronRight className="size-4 text-muted-foreground" />
          </Link>
        </aside>
      </div>
    </div>
  );
}

function Example({ kind, code }: { kind: "bad" | "good"; code: string }) {
  const bad = kind === "bad";
  return (
    <Card className={cn("overflow-hidden", bad ? "border-danger-border" : "border-success-border")}>
      <div className={cn("flex items-center gap-2 border-b px-4 py-2.5 text-[13px] font-semibold", bad ? "border-danger-border bg-danger-soft text-danger" : "border-success-border bg-success-soft text-success")}>
        {bad ? <CircleX className="size-4" /> : <CircleCheck className="size-4" />}
        {bad ? "Risky" : "Safe"}
      </div>
      <CodeView code={code} lang="yaml" annotate={false} />
    </Card>
  );
}
