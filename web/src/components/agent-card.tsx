/**
 * The AI Agent's view of one finding, for cloud cost rules and GitHub Actions
 * guardrails alike:
 *
 *   1 Finding → 2 SOT (source of truth) → 3 What to Fix → 4 Results
 *
 * Every step is short and says its basis. Explanations come from /api/agent
 * (static rules + rule catalogs); the code change and its check come from the
 * fix job's report, so the chat, the CLI and the website agree.
 */
import { ArrowLeft, ArrowRight, Bot, CircleCheck, CircleX, Code2, ExternalLink, FlaskConical } from "lucide-react";
import { useState, type ReactNode } from "react";
import { Link } from "react-router";
import { DiffView } from "@/components/diff-view";
import { Spinner } from "@/components/states";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import type { AccuracyLine, AgentCard, AgentReportItem, VerificationCheck } from "@/lib/api";
import { cn } from "@/lib/utils";

export const STEPS = ["Finding", "SOT", "What to Fix", "Results"] as const;

/** What the flow needs about a finding (an analysis card or a fix-report item). */
export type FlowCard = Pick<AgentCard, "rule_id" | "file" | "line" | "finding" | "rationale" | "remediation" | "production_impact"> &
  Partial<Pick<AgentCard, "rule_name" | "severity" | "message" | "id" | "kind" | "accuracy">>;

export interface FixState {
  /** "running": the fix job is working on this finding. */
  running?: boolean;
  /** This finding in the finished fix's report. */
  item?: AgentReportItem;
}

// ---------------------------------------------------------------- small pieces

function Label({ children }: { children: ReactNode }) {
  return <p className="mb-1 text-[11px] font-semibold tracking-wide text-muted-foreground uppercase">{children}</p>;
}

function Section({ title, children, className }: { title: string; children: ReactNode; className?: string }) {
  return (
    <section className={cn("space-y-1", className)}>
      <Label>{title}</Label>
      {children}
    </section>
  );
}

function Basis({ children }: { children: ReactNode }) {
  return (
    <div className="rounded-md border-l-2 border-primary/50 bg-primary-soft/30 px-3 py-2 text-xs">
      <span className="font-semibold">Basis: </span>
      <span className="text-muted-foreground">{children}</span>
    </div>
  );
}

function hostOf(url: string) {
  try {
    return new URL(url).host.replace(/^www\./, "");
  } catch {
    return url;
  }
}

function Links({ urls }: { urls?: string[] }) {
  if (!urls?.length) return null;
  return (
    <span className="inline-flex flex-wrap gap-x-3 gap-y-1">
      {urls.map((u) => (
        <a key={u} href={u} target="_blank" rel="noreferrer noopener" className="inline-flex items-center gap-0.5 text-xs text-primary hover:underline">
          {hostOf(u)} <ExternalLink className="size-3" />
        </a>
      ))}
    </span>
  );
}

const noUrls = (s: string) => s.replace(/:\s*https?:\/\/\S+/g, ".").replace(/\s*https?:\/\/\S+/g, "");

function CodeLines({ lines, line, loop }: { lines: { n: number; text: string }[]; line: number; loop?: number | null }) {
  return (
    <pre className="overflow-x-auto rounded-md bg-muted px-3 py-2 font-mono text-[11.5px] leading-5">
      {lines.map((ln) => (
        <div key={ln.n} className={cn(ln.n === line && "bg-danger-soft font-semibold", ln.n === loop && ln.n !== line && "bg-warning-soft")}>
          <span className="mr-3 inline-block w-8 text-right text-muted-foreground select-none">{ln.n}</span>
          {ln.text || " "}
        </div>
      ))}
    </pre>
  );
}

const ruleLink = (card: FlowCard) => (card.kind === "guardrail" || card.rule_id.startsWith("GHA-") ? "/rules?tab=guardrails" : `/rules/${card.rule_id}`);

// ---------------------------------------------------------------- 1. Finding

function FindingStep({ card }: { card: FlowCard }) {
  const [more, setMore] = useState(false);
  const ev = card.finding.evidence;
  const snip = ev.snippet;
  const near = snip?.lines.filter((l) => Math.abs(l.n - card.line) <= 1 || l.n === ev.loop_line) ?? [];
  return (
    <div className="space-y-3">
      <div className="flex flex-wrap items-center gap-2 text-[13px]">
        <Link to={ruleLink(card)} className="font-mono font-semibold text-primary hover:underline">{card.rule_id}</Link>
        {card.rule_name && <span className="font-medium">{card.rule_name}</span>}
        <span className="font-mono text-xs text-muted-foreground">{card.file}:{card.line}</span>
        {ev.test_code && <Badge tone="warning">test code</Badge>}
      </div>
      <Section title="What the AI Agent shows">
        <p className="text-[13px]">{card.finding.shows ?? card.message ?? card.finding.summary}</p>
      </Section>
      {snip && (
        <div className="space-y-2">
          <CodeLines lines={more ? snip.lines : near} line={card.line} loop={ev.loop_line} />
          <Button variant="ghost" size="sm" className="h-7" onClick={() => setMore(!more)}>
            <Code2 /> {more ? "Show less code" : "Show more code"}
          </Button>
        </div>
      )}
      <Basis>{card.finding.basis ?? "Detected by a static rule, not by AI."}</Basis>
    </div>
  );
}

// ---------------------------------------------------------------- 2. SOT

const IMPACT: Record<string, string> = { cost: "Cost", latency: "Latency", throttling: "Throttling", reliability: "Reliability" };

function SotStep({ card }: { card: FlowCard }) {
  const r = card.rationale;
  const impacts = Object.entries(r.impact_short ?? r.impact ?? {}).filter(([, v]) => v);
  return (
    <div className="space-y-3">
      <Section title="Why it matters">
        <p className="text-[13px]">{r.short_why ?? r.why}</p>
        {r.test_code_note && <p className="mt-1 rounded-md bg-warning-soft px-2 py-1 text-xs">{r.test_code_note}</p>}
      </Section>
      {impacts.length > 0 && (
        <ul className="grid gap-1.5 sm:grid-cols-2">
          {impacts.map(([k, v]) => (
            <li key={k} className="rounded-md bg-muted/60 px-2.5 py-1.5 text-xs">
              <span className="font-semibold">{IMPACT[k] ?? k}: </span>
              <span className="text-muted-foreground">{v}</span>
            </li>
          ))}
        </ul>
      )}
      <Basis>
        {r.source ?? `Rule ${card.rule_id}.`} <Links urls={r.source_links} />
      </Basis>
    </div>
  );
}

// ---------------------------------------------------------------- 3. What to Fix

function FixStep({ card, fix }: { card: FlowCard; fix?: FixState }) {
  const [diff, setDiff] = useState(false);
  const m = card.remediation;
  const p = card.production_impact;
  const item = fix?.item;
  const auto = m.auto ?? true;
  return (
    <div className="space-y-4">
      <Section title="What the AI Agent will fix">
        <p className="text-[13px] font-medium">{m.action}</p>
        <p className="flex flex-wrap items-center gap-2 text-xs text-muted-foreground">
          <Badge tone={auto ? "primary" : "warning"}>{auto ? "Automatic" : "Manual"}</Badge>
          {m.by ?? (card.kind === "guardrail" ? "exact rule-based edit (no AI)" : "AI Agent (LLM)")}
        </p>
      </Section>

      <Section title="How">
        {m.steps.length > 0 && (
          <ol className="list-decimal space-y-0.5 pl-5 text-[13px]">
            {m.steps.slice(0, 4).map((s, i) => <li key={i}>{s}</li>)}
          </ol>
        )}
        {fix?.running ? (
          <p className="flex items-center gap-2 text-xs text-primary"><Spinner /> The AI Agent is fixing this now…</p>
        ) : item ? (
          item.status === "fixed" ? (
            <div className="space-y-2 pt-1">
              <p className="flex items-center gap-1.5 text-[13px] font-medium text-success"><CircleCheck className="size-4" /> Fixed in this run</p>
              {item.explanation?.ai && item.explanation.ai.length > 0 && (
                <p className="text-xs text-muted-foreground"><span className="font-semibold text-foreground">AI Agent's note:</span> {item.explanation.ai.join(" ")}</p>
              )}
              {item.diff && (
                <>
                  <Button variant="secondary" size="sm" className="h-7" onClick={() => setDiff(!diff)}>
                    <Code2 /> {diff ? "Hide the change" : "Show the change"}
                  </Button>
                  {diff && <DiffView diff={item.diff} />}
                </>
              )}
            </div>
          ) : (
            <p className="flex items-start gap-1.5 pt-1 text-[13px] text-danger">
              <CircleX className="mt-0.5 size-4 shrink-0" /> Not fixed: {item.not_fixed_reason ?? "no safe change was found"}
            </p>
          )
        ) : (
          <p className="pt-1 text-xs text-muted-foreground">The exact code change appears here after you press the Fix button at the bottom of the page.</p>
        )}
      </Section>

      {(p.expected.length > 0 || p.risks.length > 0) && (
        <Section title="If pushed to production">
          <ul className="space-y-1 text-[13px]">
            {p.expected.slice(0, 2).map((t, i) => (
              <li key={`e${i}`} className="flex gap-2"><span className="shrink-0 font-semibold text-success">+</span><span>{t}</span></li>
            ))}
            {p.risks.slice(0, 2).map((t, i) => (
              <li key={`r${i}`} className="flex gap-2"><span className="shrink-0 font-semibold text-warning">!</span><span>{t}</span></li>
            ))}
          </ul>
          <p className="text-xs text-muted-foreground">{p.disclaimer}</p>
        </Section>
      )}

      <Basis>
        {noUrls(m.basis)}{" "}
        {m.batch?.docs && <Links urls={[m.batch.docs]} />}
      </Basis>
    </div>
  );
}

// ---------------------------------------------------------------- 4. Results

function OneLine({ l }: { l: AccuracyLine }) {
  return (
    <li className="flex flex-col gap-0.5 rounded-md bg-muted/50 px-3 py-2 sm:flex-row sm:items-baseline sm:gap-3">
      <span className="w-56 shrink-0 text-xs font-semibold">{l.label}</span>
      {l.formula ? (
        <span className="font-mono text-[13px] font-semibold">{l.formula}</span>
      ) : l.kind === "manual" ? (
        <Badge tone="outline" className="w-fit">Manual fix</Badge>
      ) : (
        <Badge tone="warning" className="w-fit">No data yet</Badge>
      )}
      <span className="text-xs text-muted-foreground">{l.text}</span>
    </li>
  );
}

const CHECK_LABEL: Record<string, string> = {
  syntax: "Still valid",
  rescan: "Scanned again",
  tests: "Tests",
  api_calls: "API calls",
};

function checkIcon(status: VerificationCheck["status"]) {
  if (status === "passed") return <CircleCheck className="size-3.5 text-success" />;
  if (status === "failed") return <CircleX className="size-3.5 text-danger" />;
  return <FlaskConical className="size-3.5 text-muted-foreground" />;
}

function thisRun(item?: AgentReportItem): AccuracyLine | null {
  const r = item?.verification?.checks.find((c) => c.name === "rescan");
  if (typeof r?.fixed !== "number" || typeof r?.left !== "number") return null;
  const fixed = r.fixed as number;
  const total = fixed + (r.left as number);
  const pct = total ? Math.round((1000 * fixed) / total) / 10 : 0;
  return {
    label: "This run (your code)",
    numerator: fixed,
    denominator: total,
    percent: pct,
    formula: `${fixed} ÷ ${total} = ${pct}%`,
    text: `${fixed} of ${total} findings in ${item!.file} were gone when the fixed file was checked again.`,
  };
}

/** The estimate for this finding: how past fixes of the same rule went (from oracle/agent/accuracy.py). */
function estimate(card: FlowCard): AccuracyLine[] {
  const lines = (card.accuracy?.fix ?? []).filter((l) => !l.label.includes("all workflow rules"));
  const order = (l: AccuracyLine) => (l.label.includes("code still works") ? 1 : 0);
  return [...lines].sort((a, b) => order(a) - order(b)).map((l) => ({
    ...l,
    label: l.kind === "manual" ? "Fixed automatically?" : l.label.includes("code still works") ? "Chance the code still works" : "Chance it gets fixed",
  }));
}

function ResultsStep({ card, fix }: { card: FlowCard; fix?: FixState }) {
  const item = fix?.item;
  const run = thisRun(item);
  const v = item?.verification;
  const est = estimate(card);
  return (
    <div className="space-y-4">
      <Section title="Scan accuracy">
        {card.accuracy?.scan.length ? (
          <ul className="space-y-1.5">
            {card.accuracy.scan.slice(0, 1).map((l) => <OneLine key={l.label} l={{ ...l, label: "How often this is a real problem" }} />)}
          </ul>
        ) : (
          <p className="text-xs text-muted-foreground">No scan accuracy for this rule yet.</p>
        )}
      </Section>

      <Section title="Estimated fix">
        {est.length ? (
          <ul className="space-y-1.5">
            {est.map((l) => <OneLine key={l.label} l={l} />)}
          </ul>
        ) : (
          <p className="text-xs text-muted-foreground">No estimate for this rule yet.</p>
        )}
      </Section>

      {item && (
        <Section title="Result of this fix">
          {run ? (
            <ul className="space-y-1.5">
              <OneLine l={run} />
            </ul>
          ) : (
            <p className="text-[13px] text-muted-foreground">
              {item.status === "fixed" ? "Fixed in this run." : `Not fixed: ${item.not_fixed_reason ?? "no safe change was found"}`}
            </p>
          )}
        </Section>
      )}

      {v && (
        <Section title="Checks on this fix">
          <ul className="space-y-1">
            {v.checks.map((c) => (
              <li key={c.name} className="flex items-start gap-2 text-xs">
                <span className="mt-px">{checkIcon(c.status)}</span>
                <span><span className="font-medium">{CHECK_LABEL[c.name] ?? c.name}:</span> <span className="text-muted-foreground">{c.summary}</span></span>
              </li>
            ))}
          </ul>
        </Section>
      )}
    </div>
  );
}

// ---------------------------------------------------------------- the flow

export function AgentFlow({ card, fix, initialStep = 0 }: { card: FlowCard; fix?: FixState; initialStep?: number }) {
  const [step, setStep] = useState(initialStep);
  const go = (n: number) => setStep(Math.max(0, Math.min(STEPS.length - 1, n)));
  return (
    <div className="overflow-hidden rounded-xl border border-primary/30 bg-background">
      <div className="flex flex-wrap items-center gap-2 border-b border-border bg-primary-soft/40 px-3 py-2">
        <Bot className="size-4 shrink-0 text-primary" />
        <span className="text-xs font-semibold">AI Agent</span>
        <nav className="ml-auto flex flex-wrap items-center gap-1" aria-label="Steps">
          {STEPS.map((s, i) => (
            <button
              key={s}
              onClick={() => go(i)}
              aria-current={i === step ? "step" : undefined}
              className={cn(
                "flex cursor-pointer items-center gap-1 rounded-full px-2.5 py-1 text-xs font-medium transition-colors",
                i === step ? "bg-primary text-primary-foreground" : "text-muted-foreground hover:bg-muted hover:text-foreground",
              )}
            >
              <span className="font-mono">{i + 1}</span> {s}
              {i < STEPS.length - 1 && <ArrowRight className="ml-0.5 size-3 opacity-50" />}
            </button>
          ))}
        </nav>
      </div>
      <div className="px-4 py-4">
        {step === 0 && <FindingStep card={card} />}
        {step === 1 && <SotStep card={card} />}
        {step === 2 && <FixStep card={card} fix={fix} />}
        {step === 3 && <ResultsStep card={card} fix={fix} />}
      </div>
      <div className="flex items-center justify-between border-t border-border px-4 py-2">
        <Button variant="ghost" size="sm" className="h-7" disabled={step === 0} onClick={() => go(step - 1)}>
          <ArrowLeft /> {step > 0 ? STEPS[step - 1] : "Back"}
        </Button>
        {step < STEPS.length - 1 && (
          <Button size="sm" className="h-7" onClick={() => go(step + 1)}>
            Next: {STEPS[step + 1]} <ArrowRight />
          </Button>
        )}
      </div>
    </div>
  );
}
