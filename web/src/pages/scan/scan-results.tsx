import { Bot, ChevronDown, CircleCheck, CircleX, Download, X, EyeOff, FileCode2, FileWarning, GitFork, Hammer, OctagonX, RotateCcw, Search, ThumbsDown, ThumbsUp, TriangleAlert, Undo2 } from "lucide-react";
import { useMemo, useState } from "react";
import { useQuery, type UseQueryResult } from "@tanstack/react-query";
import { Link, useNavigate } from "react-router";
import { AgentFlow } from "@/components/agent-card";
import { ConfirmDialog, WorkflowSteps } from "@/components/flow";
import { CodeView } from "@/components/code-view";
import { AuditSummary, FixWorkflowsPanel } from "@/components/workflow-audit";
import { langForPath } from "@/lib/highlight";
import { SeverityBadge } from "@/components/severity";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Card } from "@/components/ui/card";
import { Segmented } from "@/components/ui/segmented";
import { agentApi, type AgentAnalysis, type AgentCard, type Finding, type Verdict } from "@/lib/api";
import { findingKey, fixFindings, useWaiverChange, waiverOf, withRatings, withSkipped } from "@/lib/review";
import { ErrorBlock, LoadingBlock, Spinner } from "@/components/states";
import { useScan, type ScanSession } from "@/lib/scan-store";
import { cn, plural } from "@/lib/utils";

type SevFilter = "all" | "error" | "warning";

function download(session: ScanSession) {
  // Same shape as `cloudsmell scan` JSON output.
  const blob = new Blob([JSON.stringify({ findings: session.result.findings }, null, 2) + "\n"], { type: "application/json" });
  const url = URL.createObjectURL(blob);
  const a = Object.assign(document.createElement("a"), { href: url, download: "cloudsmell-report.json" });
  a.click();
  URL.revokeObjectURL(url);
}

export function ScanResults({ session, onReset }: { session: ScanSession; onReset: () => void }) {
  const { result, files, label } = session;
  const { summary } = result;
  const { update } = useScan();
  const rate = (f: Finding, verdict: Verdict) => {
    const current = session.ratings?.[findingKey(f)];
    update((s) => withRatings(s, [{ key: findingKey(f) }], current === verdict ? "clear" : verdict));
  };
  const [sev, setSev] = useState<SevFilter>("all");
  const [rules, setRules] = useState<Set<string>>(new Set());
  const [query, setQuery] = useState("");
  // ✕ on a finding: ask first, then leave it out of the fix.
  const skipped = new Set(session.skipped ?? []);
  const [removing, setRemoving] = useState<Pick<Finding, "file" | "line" | "rule_id"> | null>(null);
  const setSkip = (f: Pick<Finding, "file" | "line" | "rule_id">, skip: boolean) => update((s) => withSkipped(s, findingKey(f), skip));
  // The finding whose AI Agent flow is open (one at a time keeps the page calm).
  const [open, setOpen] = useState<string | null>(null);
  const analysis = useQuery({
    queryKey: ["agent-analyze", session.at, session.label, summary.total, result.waived?.length ?? 0],
    queryFn: () => agentApi.analyze(files),
    staleTime: Infinity,
    enabled: summary.total > 0,
  });
  const [selected, setSelected] = useState<{ file: string; line: number | null }>(() => ({
    file: result.findings[0]?.file ?? result.scanned[0] ?? files[0]?.path ?? "",
    line: result.findings[0]?.line ?? null,
  }));

  const ruleCounts = useMemo(() => {
    const m = new Map<string, number>();
    for (const f of result.findings) m.set(f.rule_id, (m.get(f.rule_id) ?? 0) + 1);
    return [...m.entries()].sort();
  }, [result.findings]);

  const visible = result.findings.filter(
    (f) =>
      (sev === "all" || f.severity === sev) &&
      (rules.size === 0 || rules.has(f.rule_id)) &&
      (!query || `${f.file} ${f.message} ${f.rule_id}`.toLowerCase().includes(query.toLowerCase())),
  );

  const perFile = useMemo(() => {
    const m = new Map<string, Finding[]>();
    for (const f of result.findings) m.set(f.file, [...(m.get(f.file) ?? []), f]);
    return m;
  }, [result.findings]);

  // GitHub scans return source only for files with findings, so list just those.
  const fileList = result.repository ? result.scanned.filter((p) => perFile.has(p)) : result.scanned;
  const content = files.find((f) => normalise(f.path) === selected.file)?.content;

  return (
    <div className="space-y-5">
      <div className="flex flex-wrap items-center gap-3">
        <WorkflowSteps current={0} />
        <p className="text-xs text-muted-foreground">
          {label} · {new Date(session.at).toLocaleString()}
        </p>
        <div className="flex gap-2 sm:ml-auto">
          <Button variant="secondary" size="sm" onClick={() => download(session)}>
            <Download /> JSON report
          </Button>
          <Button variant="secondary" size="sm" onClick={onReset}>
            <RotateCcw /> New scan
          </Button>
        </div>
      </div>
      <ScanChecks result={result} />
      {result.repository && <ForkNotice repo={result.repository} />}

      <div id="scan-summary" className="grid scroll-mt-20 grid-cols-2 gap-3 lg:grid-cols-4">
        <Stat label="Files scanned" value={summary.files_scanned} hint={result.skipped.length ? `${result.skipped.length} skipped` : label} />
        <Stat label="Errors" value={summary.errors} tone={summary.errors ? "danger" : undefined} hint="Block the commit" />
        <Stat label="Warnings" value={summary.warnings} tone={summary.warnings ? "warning" : undefined} hint="Review, don't block" />
        <Stat label="Rules triggered" value={ruleCounts.length} hint={ruleCounts.map(([r]) => r).join(", ") || "None"} />
      </div>

      {result.skipped.length > 0 && (
        <Card className="flex items-start gap-3 border-warning-border bg-warning-soft px-4 py-3">
          <FileWarning className="mt-0.5 size-4 shrink-0 text-warning" />
          <div className="text-[13px]">
            <p className="font-medium">{plural(result.skipped.length, "file was", "files were")} not scanned</p>
            <ul className="mt-1 space-y-0.5 text-muted-foreground">
              {result.skipped.map((s) => (
                <li key={s.path}>
                  <code className="font-mono text-xs">{s.path}</code> — {s.reason}
                </li>
              ))}
            </ul>
          </div>
        </Card>
      )}

      {summary.files_scanned > 0 && (
        <div id="scan-findings" className="grid scroll-mt-20 gap-5">
          {/* Findings */}
          <Card className="flex min-h-0 flex-col overflow-hidden">
            <div className="space-y-3 border-b border-border px-4 py-3.5">
              <div className="flex flex-wrap items-center justify-between gap-2">
                <h2 className="text-sm font-semibold">
                  Findings <span className="font-normal text-muted-foreground">({visible.length}{visible.length !== summary.total && ` of ${summary.total}`})</span>
                </h2>
                <Segmented<SevFilter>
                  ariaLabel="Severity filter"
                  size="sm"
                  value={sev}
                  onChange={setSev}
                  options={[
                    { value: "all", label: `All ${summary.total}` },
                    { value: "error", label: `Errors ${summary.errors}` },
                    { value: "warning", label: `Warnings ${summary.warnings}` },
                  ]}
                />
              </div>
              {summary.total > 0 && (
                <div className="flex flex-wrap items-center gap-2">
                  <div className="relative min-w-40 flex-1">
                    <Search className="pointer-events-none absolute top-1/2 left-2.5 size-3.5 -translate-y-1/2 text-muted-foreground" />
                    <input
                      value={query}
                      onChange={(e) => setQuery(e.target.value)}
                      placeholder="Filter by file or message"
                      className="h-8 w-full rounded-lg border border-input bg-card pr-3 pl-8 text-[13px] outline-none focus-visible:ring-2 focus-visible:ring-ring"
                    />
                  </div>
                  {ruleCounts.map(([rule, n]) => {
                    const on = rules.has(rule);
                    return (
                      <button
                        key={rule}
                        onClick={() =>
                          setRules((prev) => {
                            const next = new Set(prev);
                            if (on) next.delete(rule);
                            else next.add(rule);
                            return next;
                          })
                        }
                        aria-pressed={on}
                        className={cn(
                          "h-8 cursor-pointer rounded-lg border px-2.5 font-mono text-xs font-medium transition-colors",
                          on ? "border-primary bg-primary-soft text-primary" : "border-border text-muted-foreground hover:text-foreground",
                        )}
                      >
                        {rule} <span className="opacity-60">{n}</span>
                      </button>
                    );
                  })}
                </div>
              )}
            </div>

            {summary.total === 0 ? (
              <div className="flex flex-1 flex-col items-center justify-center gap-2 px-6 py-14 text-center">
                <CircleCheck className="size-8 text-success" />
                <p className="text-sm font-semibold">No active CloudSmell findings</p>
                <p className="max-w-xs text-[13px] text-muted-foreground">
                  {plural(summary.files_scanned, "file")} checked against {""}
                  <Link to="/rules" className="text-primary hover:underline">the active rules</Link>.
                </p>
              </div>
            ) : visible.length === 0 ? (
              <p className="px-4 py-10 text-center text-[13px] text-muted-foreground">No findings match these filters.</p>
            ) : (
              <ul className="divide-y divide-border" role="listbox" aria-label="Findings">
                {visible.map((f, i) => {
                  const active = selected.file === f.file && selected.line === f.line;
                  const verdict = session.ratings?.[findingKey(f)];
                  const key = findingKey(f);
                  const isOpen = open === key;
                  const isSkipped = skipped.has(key);
                  return (
                    <li
                      key={`${key}:${i}`}
                      role="option"
                      aria-selected={active}
                      className={cn("transition-colors", active && "bg-primary-soft/40", isSkipped && "bg-muted/40")}
                    >
                      <div className="flex items-start hover:bg-muted/60">
                        <button
                          onClick={() => {
                            setSelected({ file: f.file, line: f.line });
                            setOpen(isOpen ? null : key);
                          }}
                          aria-expanded={isOpen}
                          className="flex min-w-0 flex-1 cursor-pointer items-start gap-3 py-3 pl-4 text-left"
                        >
                          <div className={cn("w-[76px] shrink-0 pt-px", isSkipped && "opacity-50")}>
                            <SeverityBadge severity={f.severity} />
                          </div>
                          <div className="min-w-0 flex-1">
                            <p className={cn("text-[13px] leading-snug", isSkipped && "text-muted-foreground line-through decoration-muted-foreground/40")}>{f.message}</p>
                            <p className="mt-1 flex flex-wrap items-center gap-x-2 gap-y-1 text-xs text-muted-foreground">
                              <span className="font-mono font-semibold text-foreground/80">{f.rule_id}</span>
                              <span className="truncate font-mono">
                                {f.file}:{f.line}
                              </span>
                              {isSkipped && <Badge tone="outline">Removed from fix</Badge>}
                            </p>
                          </div>
                          <WhyFix open={isOpen} />
                        </button>
                        <RateButtons verdict={verdict} onRate={(v) => rate(f, v)} />
                        {isSkipped ? (
                          <UndoButton onClick={() => setSkip(f, false)} />
                        ) : (
                          <RemoveButton onClick={() => setRemoving(f)} />
                        )}
                      </div>
                      {isOpen && (
                        <div className="px-4 pb-4">
                          <FindingAgent finding={f} analysis={analysis} />
                        </div>
                      )}
                    </li>
                  );
                })}
              </ul>
            )}
          </Card>

          {/* Code */}
          <Card className="flex min-h-0 flex-col overflow-hidden">
            <div className="flex items-center gap-1 overflow-x-auto border-b border-border px-2 py-1.5">
              {fileList.map((path) => {
                const n = perFile.get(path)?.length ?? 0;
                const errors = perFile.get(path)?.some((f) => f.severity === "error");
                return (
                  <button
                    key={path}
                    onClick={() => setSelected({ file: path, line: null })}
                    className={cn(
                      "flex shrink-0 cursor-pointer items-center gap-1.5 rounded-md px-2.5 py-1.5 font-mono text-xs transition-colors",
                      selected.file === path ? "bg-muted font-medium text-foreground" : "text-muted-foreground hover:text-foreground",
                    )}
                  >
                    <FileCode2 className="size-3.5" />
                    {path}
                    {n > 0 && <Badge tone={errors ? "danger" : "warning"} className="px-1 py-0">{n}</Badge>}
                  </button>
                );
              })}
            </div>
            {content != null ? (
              <CodeView code={content} lang={langForPath(selected.file)} findings={perFile.get(selected.file)} activeLine={selected.line} className="max-h-[560px] flex-1" />
            ) : (
              <p className="px-4 py-10 text-center text-[13px] text-muted-foreground">Select a file to view its code.</p>
            )}
          </Card>
        </div>
      )}

      {(result.waived?.length ?? 0) > 0 && <WaivedList session={session} />}

      {result.guardrails && (
        <GuardrailsSection
          guard={result.guardrails}
          skipped={skipped}
          onRemove={(c) => setRemoving({ file: c.file, line: c.line, rule_id: c.rule_id })}
          onUndo={(c) => update((s) => withSkipped(s, findingKey(c), false))}
        />
      )}

      <ConfirmDialog
        open={removing != null}
        title="Remove this error from the fix?"
        confirm="Yes, remove it"
        onCancel={() => setRemoving(null)}
        onConfirm={() => {
          if (removing) setSkip(removing, true);
          setRemoving(null);
        }}
      >
        {removing && (
          <p>
            <span className="font-mono font-semibold text-foreground">{removing.rule_id}</span> in{" "}
            <span className="font-mono text-foreground">{removing.file}:{removing.line}</span> will not be fixed. It stays in your code and in the scan
            results. You can put it back with Undo.
          </p>
        )}
      </ConfirmDialog>

      <FixActions session={session} />
      <StatusBanner session={session} />
    </div>
  );
}

type GuardrailResult = NonNullable<ScanSession["result"]["guardrails"]>;

/** Show the code check for every input, including scans with no eligible files. */
function ScanChecks({ result }: { result: ScanSession["result"] }) {
  const { summary, guardrails } = result;
  const guard = guardrails?.summary;
  const checked = plural(summary.files_scanned, "file");
  const partial = result.skipped.length > 0 || !!result.repository?.truncated;
  const waived = summary.waived ?? result.waived?.length ?? 0;
  const detail = !summary.files_scanned ? "No supported source files were scanned."
    : summary.total ? `${plural(summary.total, "finding")} in the scan · ${plural(summary.errors, "error")} · ${plural(summary.warnings, "warning")}`
    : waived ? `No active findings in the ${checked} checked.`
    : `No cloud smells found in the ${checked} checked.`;
  const items = [
    {
      title: "CloudSmell",
      detail: [detail, waived ? `${waived} waived.` : "", partial ? "Scan coverage was limited." : ""].filter(Boolean).join(" "),
      bad: summary.errors > 0, warn: summary.total > 0 || partial || !summary.files_scanned,
      href: summary.files_scanned ? "#scan-findings" : "#scan-summary",
    },
    ...(guard ? [{
      title: "GitHub Actions security (workflows)",
      detail: guard.issues ? `${plural(guard.issues, "issue")} · ${plural(guard.errors, "error")} in ${plural(guard.workflows, "workflow")}`
        : guard.workflows === 0 ? "No workflows in .github/workflows"
        : `All ${plural(guard.workflows, "workflow")} pass ${guard.rules_checked} rules`,
      bad: guard.errors > 0, warn: guard.issues > 0, href: "#scan-guardrails",
    }] : []),
  ];
  return (
    <div role="status" className={cn("grid gap-3", guard && "sm:grid-cols-2")}>
      {items.map((it) => (
        <a
          key={it.title}
          href={it.href}
          className={cn(
            "flex items-center gap-3 rounded-xl border px-4 py-3 transition-colors hover:shadow-xs",
            it.bad ? "border-danger-border bg-danger-soft" : it.warn ? "border-warning-border bg-warning-soft" : "border-success-border bg-success-soft",
          )}
        >
          {it.bad ? <CircleX className="size-5 shrink-0 text-danger" /> : it.warn ? <TriangleAlert className="size-5 shrink-0 text-warning" /> : <CircleCheck className="size-5 shrink-0 text-success" />}
          <div className="min-w-0">
            <p className="text-[13px] font-semibold">{it.title}</p>
            <p className="text-xs text-muted-foreground">{it.detail}</p>
          </div>
        </a>
      ))}
    </div>
  );
}

/** GitHub Actions findings, each with the same AI Agent flow as the cloud cost findings. */
function GuardrailsSection({ guard, skipped, onRemove, onUndo }: {
  guard: GuardrailResult;
  skipped: Set<string>;
  onRemove: (card: AgentCard) => void;
  onUndo: (card: AgentCard) => void;
}) {
  const [open, setOpen] = useState<string | null>(null);
  const total = guard.summary.issues;
  const cards = useQuery({
    queryKey: ["agent-guardrails", Object.keys(guard.files).sort().join("|"), total],
    queryFn: () => agentApi.guardrails(guard.files),
    staleTime: Infinity,
    enabled: total > 0,
  });
  return (
    <Card id="scan-guardrails" className="scroll-mt-20 overflow-hidden">
      <div className="space-y-3 border-b border-border px-4 py-3.5">
        <div className="flex flex-wrap items-baseline justify-between gap-2">
          <h2 className="text-sm font-semibold">
            GitHub Actions findings <span className="font-normal text-muted-foreground">({total})</span>
          </h2>
          <Link to="/rules?tab=guardrails" className="text-xs font-medium text-primary hover:underline">
            What the {guard.summary.rules_checked} rules check
          </Link>
        </div>
        <AuditSummary summary={guard.summary} />
      </div>
      {guard.summary.workflows === 0 && total === 0 ? (
        <p className="px-4 py-6 text-center text-[13px] text-muted-foreground">No workflows in <code className="font-mono">.github/workflows/</code>, so there is nothing to check.</p>
      ) : total === 0 ? (
        <p className="flex items-center justify-center gap-2 px-4 py-6 text-[13px] text-muted-foreground"><CircleCheck className="size-4 text-success" /> Every workflow passes all rules.</p>
      ) : cards.isPending ? (
        <LoadingBlock label="The AI Agent is preparing the explanations…" />
      ) : cards.error ? (
        <div className="p-4"><ErrorBlock error={cards.error} /></div>
      ) : (
        <ul className="divide-y divide-border">
          {cards.data.cards.map((c) => (
            <GuardrailRow
              key={c.id}
              card={c}
              open={open === c.id}
              onToggle={() => setOpen(open === c.id ? null : c.id)}
              removed={skipped.has(findingKey(c))}
              onRemove={() => onRemove(c)}
              onUndo={() => onUndo(c)}
            />
          ))}
        </ul>
      )}
    </Card>
  );
}

function GuardrailRow({ card, open, onToggle, removed, onRemove, onUndo }: {
  card: AgentCard;
  open: boolean;
  onToggle: () => void;
  removed: boolean;
  onRemove: () => void;
  onUndo: () => void;
}) {
  return (
    <li className={cn(removed && "bg-muted/40")}>
      <div className="flex items-start hover:bg-muted/60">
        <button onClick={onToggle} aria-expanded={open} className="flex min-w-0 flex-1 cursor-pointer items-start gap-3 py-3 pl-4 text-left">
          <div className={cn("w-[76px] shrink-0 pt-px", removed && "opacity-50")}>
            <SeverityBadge severity={card.severity} />
          </div>
          <div className="min-w-0 flex-1">
            <p className={cn("text-[13px] leading-snug", removed && "text-muted-foreground line-through decoration-muted-foreground/40")}>
              <span className="font-medium">{card.rule_name}</span> — {card.message}
            </p>
            <p className="mt-1 flex flex-wrap items-center gap-x-2 gap-y-1 text-xs text-muted-foreground">
              <span className="font-mono font-semibold text-foreground/80">{card.rule_id}</span>
              <span className="truncate font-mono">{card.file}:{card.line}</span>
              {card.remediation.auto === false && <Badge tone="outline">manual fix</Badge>}
              {removed && <Badge tone="outline">Removed from fix</Badge>}
            </p>
          </div>
          <WhyFix open={open} />
        </button>
        {removed ? <UndoButton onClick={onUndo} /> : <RemoveButton onClick={onRemove} />}
      </div>
      {open && (
        <div className="px-4 pb-4">
          <AgentFlow card={card} />
        </div>
      )}
    </li>
  );
}

function WhyFix({ open }: { open: boolean }) {
  return (
    <span
      className={cn(
        "mt-0.5 flex shrink-0 items-center gap-1 rounded-full border px-2.5 py-1 text-xs font-medium",
        open ? "border-primary bg-primary text-primary-foreground" : "border-primary/40 text-primary",
      )}
    >
      <Bot className="size-3.5" /> {open ? "Close" : "Why & fix"}
      <ChevronDown className={cn("size-3.5 transition-transform", open && "rotate-180")} />
    </span>
  );
}

function UndoButton({ onClick }: { onClick: () => void }) {
  return (
    <button
      onClick={onClick}
      className="mt-2.5 mr-3 ml-2 flex h-7 shrink-0 cursor-pointer items-center gap-1 rounded-md border border-border px-2 text-xs font-medium text-muted-foreground hover:bg-muted hover:text-foreground"
    >
      <Undo2 className="size-3.5" /> Undo
    </button>
  );
}

/** ✕: leave this finding out of the fix (asks for confirmation first). */
function RemoveButton({ onClick }: { onClick: () => void }) {
  return (
    <div className="group/remove relative shrink-0 py-2.5 pr-3">
      <button
        onClick={onClick}
        aria-label="Remove this error from the fix"
        className="flex size-7 cursor-pointer items-center justify-center rounded-md text-muted-foreground/60 transition-colors hover:bg-danger-soft hover:text-danger focus-visible:ring-2 focus-visible:ring-ring focus-visible:outline-none"
      >
        <X className="size-4" />
      </button>
      <span
        role="tooltip"
        className="pointer-events-none absolute top-1/2 right-full z-20 mr-1 -translate-y-1/2 rounded-md bg-foreground px-2 py-1 text-xs font-medium whitespace-nowrap text-background opacity-0 shadow-md transition-opacity group-focus-within/remove:opacity-100 group-hover/remove:opacity-100"
      >
        Remove this error from the fix
      </span>
    </div>
  );
}

function RateButtons({ verdict, onRate }: { verdict?: Verdict; onRate: (v: Verdict) => void }) {
  const base = "flex size-7 cursor-pointer items-center justify-center rounded-md transition-colors [&_svg]:size-3.5";
  return (
    <div className="flex shrink-0 items-center gap-0.5 py-2.5 pr-3 pl-1">
      <button
        onClick={() => onRate("correct")}
        aria-pressed={verdict === "correct"}
        title="Correct finding"
        className={cn(base, verdict === "correct" ? "bg-success-soft text-success" : "text-muted-foreground/60 hover:bg-muted hover:text-foreground")}
      >
        <ThumbsUp />
      </button>
      <button
        onClick={() => onRate("false_positive")}
        aria-pressed={verdict === "false_positive"}
        title="False positive"
        className={cn(base, verdict === "false_positive" ? "bg-danger-soft text-danger" : "text-muted-foreground/60 hover:bg-muted hover:text-foreground")}
      >
        <ThumbsDown />
      </button>
    </div>
  );
}

/** Findings excluded by cloudcostguard-waivers.yml, each with a button to include it again. */
function WaivedList({ session }: { session: ScanSession }) {
  const change = useWaiverChange();
  const waived = session.result.waived ?? [];
  return (
    <Card className="overflow-hidden">
      <div className="flex flex-wrap items-center gap-2 border-b border-border px-4 py-3">
        <EyeOff className="size-4 text-muted-foreground" />
        <h2 className="text-sm font-semibold">
          Waived <span className="font-normal text-muted-foreground">({waived.length})</span>
        </h2>
        <p className="text-xs text-muted-foreground">
          Excluded by <code className="font-mono">cloudcostguard-waivers.yml</code>; not counted, not fixed.
          {session.waiversEdited && " Changed here: the file goes into the fix's pull request."}
        </p>
      </div>
      <ul className="divide-y divide-border">
        {waived.map((f, i) => {
          const w = waiverOf(session.result, f);
          return (
            <li key={`${findingKey(f)}:${i}`} className="flex items-start gap-3 px-4 py-2.5">
              <div className="w-[76px] shrink-0 pt-px opacity-60">
                <SeverityBadge severity={f.severity} />
              </div>
              <div className="min-w-0 flex-1">
                <p className="text-[13px] leading-snug text-muted-foreground line-through decoration-muted-foreground/40">{f.message}</p>
                <p className="mt-1 flex flex-wrap gap-x-2 text-xs text-muted-foreground">
                  <span className="font-mono font-semibold">{f.rule_id}</span>
                  <span className="font-mono">{f.file}:{f.line}</span>
                  <span>Reason: {f.reason}</span>
                  {w && w.line == null && <Badge tone="outline">whole file</Badge>}
                </p>
              </div>
              {w && (
                <Button variant="secondary" size="sm" disabled={change.isPending} onClick={() => change.mutate({ remove: [w] })}>
                  {change.isPending && change.variables?.remove?.[0] === w ? <Spinner /> : <Undo2 />} Include again
                </Button>
              )}
            </li>
          );
        })}
      </ul>
      {change.error && <p className="border-t border-border px-4 py-2 text-xs text-danger">{change.error.message}</p>}
    </Card>
  );
}

/** The AI Agent for one finding: Finding → SOT → What to Fix → Results. Fixing is done with the button at the bottom. */
function FindingAgent({ finding, analysis }: { finding: Finding; analysis: UseQueryResult<AgentAnalysis> }) {
  if (analysis.isPending) return <LoadingBlock label="The AI Agent is preparing the explanation…" />;
  if (analysis.error) return <ErrorBlock error={analysis.error} />;
  const card = analysis.data.cards.find((c) => c.file === finding.file && c.line === finding.line && c.rule_id === finding.rule_id);
  if (!card) return <p className="text-[13px] text-muted-foreground">No explanation for this finding.</p>;
  return <AgentFlow card={card} />;
}

function normalise(p: string) {
  return p.replace(/\\/g, "/").split("/").filter((s) => s && s !== "." && s !== "..").join("/");
}

/** The result of the scan as a commit gate (shown last, after everything it is based on). */
function StatusBanner({ session }: { session: ScanSession }) {
  const s = session.result.summary;
  const blocked = s.blocked;
  const empty = !blocked && s.files_scanned === 0;
  return (
    <div
      className={cn(
        "flex items-start gap-3 rounded-xl border px-5 py-4",
        blocked ? "border-danger-border bg-danger-soft" : empty ? "border-warning-border bg-warning-soft" : "border-success-border bg-success-soft",
      )}
    >
      {blocked ? (
        <OctagonX className="mt-0.5 size-5 shrink-0 text-danger" />
      ) : empty ? (
        <FileWarning className="mt-0.5 size-5 shrink-0 text-warning" />
      ) : (
        <CircleCheck className="mt-0.5 size-5 shrink-0 text-success" />
      )}
      <div>
        <p className="text-[15px] font-semibold">
          {blocked ? "Commit would be blocked" : s.files_scanned === 0 ? "Nothing was scanned" : "No blocking cloud cost smells"}
        </p>
        <p className="mt-0.5 text-[13px] text-muted-foreground">
          {blocked
            ? `${plural(s.errors, "error-severity smell")} must be fixed or waived.`
            : s.warnings
              ? `${plural(s.warnings, "warning")} to review — warnings don't block.`
              : s.files_scanned
                ? "The active rules reported no unwaived findings in the scanned files."
                : "No Python, TypeScript, Java and C# files could be scanned."}{" "}
          Equivalent to <code className="rounded bg-card/70 px-1 py-0.5 font-mono text-xs">cloudsmell scan</code> exiting with{" "}
          <span className="font-mono text-xs font-semibold">{s.exit_code}</span>.
        </p>
      </div>
    </div>
  );
}

/** Step 2 of the workflow: the Fix buttons, at the bottom after the findings they fix. */
function FixActions({ session }: { session: ScanSession }) {
  const s = session.result.summary;
  const guard = session.result.guardrails;
  const navigate = useNavigate();
  const { update } = useScan();
  const choose = (kind: "guardrails" | "code") => navigate(`/fix?choose=${kind}&operation=${crypto.randomUUID()}`);
  const toFix = fixFindings(session);
  const removed = s.total - toFix.length;
  const files = new Set(toFix.map((f) => f.file)).size;
  if (!s.total && !guard?.summary.issues) return null;
  return (
    <Card id="next-fix" className="space-y-4 border-primary/30 px-5 py-4">
      <div>
        <h2 className="flex items-center gap-2 text-sm font-semibold"><Hammer className="size-4 text-primary" /> Next: fix</h2>
        <p className="mt-0.5 text-[13px] text-muted-foreground">
          The AI Agent fixes the findings, checks every change again and shows the results. Nothing is committed until you approve the pull request.
        </p>
      </div>
      {s.total > 0 && (
        <div className="flex flex-col gap-3 rounded-lg border border-border px-4 py-3 sm:flex-row sm:items-center">
          <div className="min-w-0 flex-1">
            <p className="text-[13px] font-semibold">
              Cloud cost findings ({toFix.length}){removed > 0 && <span className="font-normal text-muted-foreground"> · {removed} removed by you</span>}
            </p>
            <p className="text-xs text-muted-foreground">
              {toFix.length
                ? `The AI model rewrites ${plural(files, "file")}; each fixed file is scanned again. Keys and passwords are removed before anything is sent.`
                : "Every finding was removed from the fix. Press Undo on a finding to fix it."}
            </p>
          </div>
          <Button onClick={() => choose("code")} disabled={toFix.length === 0} className="shrink-0">
            <Bot /> Fix with AI Agent
          </Button>
        </div>
      )}
      {guard && guard.summary.issues > 0 && (
        <FixWorkflowsPanel
          source={{ files: guard.files, repository: session.result.repository ?? null, label: session.label }}
          workflows={guard.workflows}
          repository={guard.repository}
          historyId={session.historyId}
          onChoose={() => choose("guardrails")}
          settings={session.workflowSettings}
          onSettings={(workflowSettings) => update((s) => ({ ...s, workflowSettings }))}
          skipped={session.skipped}
        />
      )}
    </Card>
  );
}

/** Phase 3 pushes fixes to the user's fork, so say whether the scanned repository is one. */
function ForkNotice({ repo }: { repo: NonNullable<ScanSession["result"]["repository"]> }) {
  if (repo.fork) {
    return (
      <div className="flex items-start gap-2 rounded-lg border border-border bg-card px-4 py-2.5 text-[13px]">
        <GitFork className="mt-0.5 size-4 shrink-0 text-success" />
        <p>
          <span className="font-semibold">{repo.owner}/{repo.repo}</span> is a fork of{" "}
          <span className="font-semibold">{repo.parent}</span>. Fixes can be pushed here and a Pull Request raised to{" "}
          {repo.parent}.
        </p>
      </div>
    );
  }
  const text =
    repo.fork === false
      ? <>This repository is <span className="font-semibold">not a fork</span>. To raise a Pull Request with fixes, fork{" "}
          <span className="font-semibold">{repo.owner}/{repo.repo}</span> on GitHub and scan your fork&apos;s URL, unless you
          own this repository and want the Pull Request inside it.</>
      : <>Could not check whether this repository is a fork (GitHub API unavailable or rate limited). To raise a Pull
          Request with fixes, scan your fork&apos;s URL.</>;
  return (
    <div className="flex items-start gap-2 rounded-lg border border-warning-border bg-warning-soft px-4 py-2.5 text-[13px]">
      <TriangleAlert className="mt-0.5 size-4 shrink-0 text-warning" />
      <p>{text}</p>
    </div>
  );
}


function Stat({ label, value, hint, tone }: { label: string; value: number | string; hint?: string; tone?: "danger" | "warning" | "success" }) {
  return (
    <Card className="px-4 py-3.5">
      <p className="text-xs font-medium text-muted-foreground">{label}</p>
      <p className={cn("mt-1 text-2xl font-semibold tabular-nums tracking-tight", tone === "danger" && "text-danger", tone === "warning" && "text-warning", tone === "success" && "text-success")}>
        {value}
      </p>
      {hint && <p className="mt-0.5 truncate text-xs text-muted-foreground" title={hint}>{hint}</p>}
    </Card>
  );
}
