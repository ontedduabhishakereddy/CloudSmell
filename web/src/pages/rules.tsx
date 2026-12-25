import { useQuery } from "@tanstack/react-query";
import { ArrowLeft, ChevronRight, CircleCheck, CircleX, Info, Lightbulb, Microscope } from "lucide-react";
import type { ReactNode } from "react";
import Markdown from "react-markdown";
import { Link, useParams, useSearchParams } from "react-router";
import { Segmented } from "@/components/ui/segmented";
import { GuardrailsTab } from "./guardrails";
import { GuardrailRuleDetail } from "@/components/guardrail-rules";
import remarkGfm from "remark-gfm";
import { CodeView } from "@/components/code-view";
import { PageHeader } from "@/components/page-header";
import { ScopeCard } from "@/components/scope-card";
import { SeverityBadge } from "@/components/severity";
import { ErrorBlock, LoadingBlock } from "@/components/states";
import { Badge } from "@/components/ui/badge";
import { Card } from "@/components/ui/card";
import { api, type Rule } from "@/lib/api";
import { cn } from "@/lib/utils";

type RulesTab = "cloud" | "guardrails";

export function RulesPage() {
  const [params, setParams] = useSearchParams();
  const tab: RulesTab = params.get("tab") === "guardrails" ? "guardrails" : "cloud";
  return (
    <div className="space-y-6">
      <PageHeader
        title="Rules"
        description="Every rule the scan checks: cloud cost rules for your code, and security guardrails for your GitHub Actions workflows. Click a rule to see a bad and a good example."
      />
      <Segmented<RulesTab>
        ariaLabel="Rule set"
        value={tab}
        onChange={(t) => setParams(t === "guardrails" ? { tab: "guardrails" } : {}, { replace: true })}
        options={[
          { value: "cloud", label: "Cloud cost rules" },
          { value: "guardrails", label: "GitHub Actions guardrails" },
        ]}
      />
      <ScopeCard />
      {tab === "cloud" ? <CloudRules /> : <GuardrailsTab />}
    </div>
  );
}

function CloudRules() {
  const { data, isPending, error } = useQuery({ queryKey: ["rules"], queryFn: api.rules });
  return (
    <div className="space-y-6">
      {data && (
        <p className="text-[13px] text-muted-foreground">
          The cloud smell catalog <Badge tone="outline">v{data.version}</Badge>. Each rule has a stable ID; active rules have Python, TypeScript, Java and C# detectors today, planned rules are catalogued for later phases.
        </p>
      )}
      {isPending ? (
        <LoadingBlock label="Loading rules…" />
      ) : error ? (
        <ErrorBlock error={error} />
      ) : (
        <>
          <Section title="Active" count={data.rules.filter((r) => r.status === "active").length}>
            {data.rules.filter((r) => r.status === "active").map((r) => <RuleCard key={r.id} rule={r} />)}
          </Section>
          <Section title="Planned" count={data.rules.filter((r) => r.status !== "active").length}>
            {data.rules.filter((r) => r.status !== "active").map((r) => <RuleCard key={r.id} rule={r} />)}
          </Section>
        </>
      )}
    </div>
  );
}

function Section({ title, count, children }: { title: string; count: number; children: ReactNode }) {
  return (
    <section>
      <h2 className="mb-3 flex items-center gap-2 text-sm font-semibold">
        {title} <span className="rounded-full bg-muted px-2 py-0.5 text-xs font-medium text-muted-foreground">{count}</span>
      </h2>
      <div className="grid gap-3 md:grid-cols-2 xl:grid-cols-3">{children}</div>
    </section>
  );
}

function RuleCard({ rule }: { rule: Rule }) {
  const active = rule.status === "active";
  const body = (
    <Card className={cn("flex h-full flex-col p-5 transition-colors", active ? "group-hover:border-primary/40 group-hover:shadow-sm" : "bg-card/50")}>
      <div className="flex items-center justify-between gap-2">
        <code className="font-mono text-xs font-semibold text-muted-foreground">{rule.id}</code>
        {active ? <SeverityBadge severity={rule.severity} /> : <Badge tone="outline">Planned</Badge>}
      </div>
      <h3 className={cn("mt-2 text-[15px] font-semibold tracking-tight", !active && "text-muted-foreground")}>{rule.name}</h3>
      <p className="mt-1.5 line-clamp-3 flex-1 text-[13px] leading-relaxed text-muted-foreground">{rule.description}</p>
      <div className="mt-4 flex items-center justify-between text-xs text-muted-foreground">
        <span>{rule.languages.length ? rule.languages.map(cap).join(", ") : "No detectors yet"}</span>
        {active && (
          <span className="flex items-center gap-0.5 font-medium text-primary">
            Details <ChevronRight className="size-3.5 transition-transform group-hover:translate-x-0.5" />
          </span>
        )}
      </div>
    </Card>
  );
  return active ? (
    <Link to={`/rules/${rule.id}`} className="group block rounded-xl focus-visible:ring-2 focus-visible:ring-ring focus-visible:outline-none">
      {body}
    </Link>
  ) : (
    <div>{body}</div>
  );
}

const cap = (s: string) => s.charAt(0).toUpperCase() + s.slice(1);

export function RuleDetailPage() {
  const { id = "" } = useParams();
  return id.toUpperCase().startsWith("GHA-") ? <GuardrailRuleDetail /> : <CloudRuleDetail id={id} />;
}

function CloudRuleDetail({ id }: { id: string }) {
  const { data: rule, isPending, error } = useQuery({ queryKey: ["rule", id.toUpperCase()], queryFn: () => api.rule(id) });

  if (isPending) return <LoadingBlock label="Loading rule…" />;
  if (error)
    return (
      <ErrorBlock
        error={error}
        action={<Link to="/rules" className="text-[13px] font-medium text-primary hover:underline">Back to rules</Link>}
      />
    );

  const summary = rule.mapping?.summary;

  return (
    <div className="space-y-6">
      <Link to="/rules" className="inline-flex items-center gap-1.5 text-[13px] text-muted-foreground hover:text-foreground">
        <ArrowLeft className="size-3.5" /> All rules
      </Link>
      <PageHeader
        eyebrow={
          <div className="flex flex-wrap items-center gap-2">
            <code className="font-mono text-xs font-semibold text-muted-foreground">{rule.id}</code>
            {rule.status === "active" ? <SeverityBadge severity={rule.severity} /> : <Badge tone="outline">Planned</Badge>}
            {rule.languages.map((l) => <Badge key={l} tone="primary">{cap(l)}</Badge>)}
          </div>
        }
        title={rule.name}
        description={rule.description}
      />

      <div className="grid gap-5 lg:grid-cols-[minmax(0,1fr)_320px]">
        <div className="min-w-0 space-y-5">
          {rule.examples && (rule.examples.bad || rule.examples.good) && (
            <div className="grid gap-4 2xl:grid-cols-2">
              {rule.examples.bad && <Example kind="bad" code={rule.examples.bad} />}
              {rule.examples.good && <Example kind="good" code={rule.examples.good} />}
            </div>
          )}

          {rule.detection && (
            <InfoCard icon={<Microscope />} title="How it's detected">
              <p>{rule.detection}</p>
            </InfoCard>
          )}

          {rule.mapping?.markdown && (
            <InfoCard icon={<Info />} title="Prior art — overlapping public detectors">
              <div className="prose-doc">
                <Markdown
                  remarkPlugins={[remarkGfm]}
                  components={{
                    table: ({ children }) => (
                      <div className="table-wrap">
                        <table>{children}</table>
                      </div>
                    ),
                    a: ({ href, children }) => (
                      <a href={href} target="_blank" rel="noreferrer noopener">{children}</a>
                    ),
                  }}
                >
                  {rule.mapping.markdown}
                </Markdown>
              </div>
            </InfoCard>
          )}
        </div>

        <aside className="space-y-4">
          {rule.fix_hint && (
            <Card className="border-primary/30 bg-primary-soft/50 p-4">
              <p className="flex items-center gap-2 text-sm font-semibold text-primary">
                <Lightbulb className="size-4" /> How to fix
              </p>
              <p className="mt-2 text-[13px] leading-relaxed">{rule.fix_hint}</p>
            </Card>
          )}
          {rule.limitations && (
            <Card className="p-4">
              <p className="text-sm font-semibold">Known limitations</p>
              <p className="mt-2 text-[13px] leading-relaxed text-muted-foreground">{rule.limitations}</p>
            </Card>
          )}
          {summary && (
            <Card className="p-4">
              <p className="text-sm font-semibold">Credit</p>
              <dl className="mt-2 space-y-2.5 text-[13px]">
                <div>
                  <dt className="text-xs text-muted-foreground">Existing public detector</dt>
                  <dd className="mt-0.5">{summary.prior_detector}</dd>
                </div>
                <div>
                  <dt className="text-xs text-muted-foreground">What CloudCostGuard adds</dt>
                  <dd className="mt-0.5">{summary.what_we_add}</dd>
                </div>
              </dl>
            </Card>
          )}
          {rule.status === "active" && (
            <Link
              to="/scan"
              className="flex items-center justify-between rounded-xl border border-border bg-card px-4 py-3 text-[13px] font-medium hover:bg-muted"
            >
              Scan code for {rule.id} <ChevronRight className="size-4 text-muted-foreground" />
            </Link>
          )}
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
        {bad ? "Smelly" : "Efficient"}
      </div>
      <CodeView code={code} annotate={false} />
    </Card>
  );
}

function InfoCard({ icon, title, children }: { icon: ReactNode; title: string; children: ReactNode }) {
  return (
    <Card className="p-5">
      <p className="flex items-center gap-2 text-sm font-semibold [&_svg]:size-4 [&_svg]:text-muted-foreground">
        {icon} {title}
      </p>
      <div className="mt-2.5 text-[13px] leading-relaxed text-muted-foreground">{children}</div>
    </Card>
  );
}
