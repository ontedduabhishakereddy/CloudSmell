/**
 * Scope and limits of the AI Agent (requirements 9 and 10), from /api/agent/overview: the same text the chatbot
 * gives (oracle/agent/knowledge.scope and core.overview), so the two never disagree.
 */
import { useQuery } from "@tanstack/react-query";
import { Ban, ChevronDown, Code2, FlaskConical, Lock, Microscope, Settings2 } from "lucide-react";
import { useState, type ReactNode } from "react";
import { agentApi } from "@/lib/api";
import { cn } from "@/lib/utils";
import { ErrorBlock, Spinner } from "./states";

function list(v: unknown): string[] {
  if (Array.isArray(v)) return v.filter((x): x is string => typeof x === "string");
  return typeof v === "string" && v ? [v] : [];
}

export function ScopeCard() {
  const [open, setOpen] = useState(false);
  const { data, isPending, error } = useQuery({ queryKey: ["agent-overview"], queryFn: agentApi.overview, staleTime: 5 * 60_000 });
  const s = data?.scope;
  const cfg = s?.configuration as { file?: string; options?: string[]; waivers?: string } | undefined;
  return (
    <div className="overflow-hidden rounded-xl border border-border bg-card shadow-[0_1px_2px_rgba(15,23,42,0.04)]">
      <button
        type="button"
        onClick={() => setOpen(!open)}
        aria-expanded={open}
        className="flex w-full cursor-pointer items-center gap-3 px-5 py-3.5 text-left hover:bg-muted/40"
      >
        <Microscope className="size-4 text-primary" />
        <span className="min-w-0 flex-1">
          <span className="block text-sm font-semibold">Scope and limits</span>
          <span className="block text-xs text-muted-foreground">
            Supported languages, how detection and verification work, what is sent to the AI, and what is out of scope.
          </span>
        </span>
        {isPending && <Spinner />}
        <ChevronDown className={cn("size-4 text-muted-foreground transition-transform", open && "rotate-180")} />
      </button>
      {open && (
        <div className="border-t border-border px-5 py-5">
          {error ? (
            <ErrorBlock error={error} />
          ) : s && data ? (
            <div className="grid gap-x-8 gap-y-6 md:grid-cols-2">
              <Block icon={<Code2 />} title="Supported languages and SDKs">
                <ul className="space-y-1">
                  {s.languages.map((l) => (
                    <li key={l.language}><span className="font-medium text-foreground">{l.language}</span>: {l.sdks}</li>
                  ))}
                  <li><span className="font-medium text-foreground">GitHub Actions</span>: workflow files, checked against the guardrail rules</li>
                </ul>
              </Block>
              <Block icon={<Microscope />} title="How detection works">
                <Bullets items={list(s.detection)} />
              </Block>
              <Block icon={<FlaskConical />} title="How fixes are verified">
                <Bullets items={list(s.verification)} />
              </Block>
              <Block icon={<Lock />} title="What is sent to the AI">
                <Bullets items={list(data.llm_data.sent)} />
                <p className="mt-2 text-xs font-semibold text-foreground">Never sent</p>
                <Bullets items={list(data.llm_data.not_sent)} />
              </Block>
              <Block icon={<Ban />} title="Out of scope">
                <Bullets items={list(s.out_of_scope)} />
              </Block>
              {cfg && (
                <Block icon={<Settings2 />} title={`Configuration (${cfg.file ?? ".cloudcostguard.yml"})`}>
                  <Bullets items={list(cfg.options)} mono />
                  {cfg.waivers && <p className="mt-2">{cfg.waivers}</p>}
                </Block>
              )}
            </div>
          ) : null}
        </div>
      )}
    </div>
  );
}

function Block({ icon, title, children }: { icon: ReactNode; title: string; children: ReactNode }) {
  return (
    <div className="text-[13px] leading-relaxed text-muted-foreground">
      <p className="mb-2 flex items-center gap-2 text-sm font-semibold text-foreground [&_svg]:size-4 [&_svg]:text-primary">{icon}{title}</p>
      {children}
    </div>
  );
}

function Bullets({ items, mono }: { items: string[]; mono?: boolean }) {
  return (
    <ul className="list-disc space-y-1 pl-4 marker:text-border">
      {items.map((t) => (
        <li key={t} className={cn(mono && "[&>code]:font-mono")}>
          {mono && t.includes(":") ? <><code className="text-xs text-foreground">{t.split(":")[0]}</code>:{t.slice(t.indexOf(":") + 1)}</> : t}
        </li>
      ))}
    </ul>
  );
}
