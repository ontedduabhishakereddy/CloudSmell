import { useQuery } from "@tanstack/react-query";
import { Bot, FileCheck2, FolderGit2, GitCommitHorizontal, GitPullRequest, Settings2, ShieldAlert, ShieldCheck } from "lucide-react";
import type { ReactNode } from "react";
import { Link } from "react-router";
import { CodeView } from "@/components/code-view";
import { CopyButton } from "@/components/copy-button";
import { ErrorBlock, LoadingBlock } from "@/components/states";
import { Badge } from "@/components/ui/badge";
import { Card } from "@/components/ui/card";
import { benchApi } from "@/lib/api";
import { AuditResult, RepoGuardrailCheck } from "@/components/workflow-audit";
import { GuardrailRulesGrid, GuardrailStats } from "@/components/guardrail-rules";

const SECTIONS = [
  { id: "config", label: "Configuration" },
  { id: "waivers", label: "Waivers" },
  { id: "precommit", label: "Pre-commit hook" },
  { id: "mcp", label: "MCP server" },
  { id: "ci", label: "CI check" },
  { id: "repo-check", label: "Check a repository" },
  { id: "security", label: "Workflow security" },
];

/** The "GitHub Actions guardrails" tab of the Rules page. */
export function GuardrailsTab() {
  const { data, isPending, error } = useQuery({ queryKey: ["guardrails"], queryFn: benchApi.guardrails });

  return (
    <div className="space-y-6">
      <p className="text-[13px] text-muted-foreground">
        Simple safety rules for your GitHub Actions workflows. Each one stops a real way attackers get in, or a job that wastes money. Click a rule to see a risky and a safe example.
      </p>

      {isPending ? (
        <LoadingBlock />
      ) : error ? (
        <ErrorBlock error={error} />
      ) : (
        <>
        <GuardrailStats rules={data.workflow_security.rules} />
        <GuardrailRulesGrid rules={data.workflow_security.rules} />

        <div className="space-y-3 border-t border-border pt-6">
          <h2 className="text-sm font-semibold">Use the guardrails in your project</h2>
          <div className="grid gap-3 sm:grid-cols-3">
            <Pill icon={<GitCommitHorizontal />} title="Pre-commit" text="Blocks commits with error-severity smells" />
            <Pill icon={<Bot />} title="MCP server" text="Agents call cloudsmell_scan while coding" />
            <Pill icon={<GitPullRequest />} title="GitHub Actions" text="Comments a smell summary on every PR" />
          </div>
        </div>

        <div className="grid gap-6 lg:grid-cols-[180px_minmax(0,1fr)]">
          <nav className="hidden lg:block" aria-label="On this page">
            <ul className="sticky top-20 space-y-1 text-[13px]">
              {SECTIONS.map((s) => (
                <li key={s.id}>
                  <a href={`#${s.id}`} className="block rounded-md px-2.5 py-1.5 text-muted-foreground hover:bg-muted hover:text-foreground">{s.label}</a>
                </li>
              ))}
            </ul>
          </nav>

          <div className="min-w-0 space-y-6">
            <Section id="config" icon={<Settings2 />} title="Configuration" subtitle={data.config?.path ?? ".cloudcostguard.yml"}>
              {data.config_error ? (
                <p className="text-[13px] text-danger">{data.config_error}</p>
              ) : data.config ? (
                <dl className="grid gap-3 sm:grid-cols-2">
                  <Item label="Enabled rules">
                    <div className="flex flex-wrap gap-1.5">
                      {(data.config.enabled_rules ?? ["all active rules"]).map((r) => (
                        <Link key={r} to={`/rules/${r}`}><Badge tone="primary" className="font-mono">{r}</Badge></Link>
                      ))}
                    </div>
                  </Item>
                  <Item label="Emulator">
                    <span className="font-mono text-[13px]">{data.config.endpoint ?? data.config.emulator}</span>
                  </Item>
                  <Item label="LLM (fixer and model runs)">
                    <span className="font-mono text-[13px]">{data.config.llm.provider} · {data.config.llm.model}</span>
                  </Item>
                  <Item label="API key variable">
                    <span className="font-mono text-[13px]">{data.config.llm.api_key_env}</span>
                    <span className="ml-1.5 text-xs text-muted-foreground">(read from the environment, never from the file)</span>
                  </Item>
                </dl>
              ) : null}
              {data.config_yaml && <FileBlock name=".cloudcostguard.yml" code={data.config_yaml} lang="yaml" />}
            </Section>

            <Section id="waivers" icon={<FileCheck2 />} title="Waivers" subtitle="Documented exceptions; each one needs a reason">
              {data.config && data.config.waivers.length > 0 ? (
                <div className="overflow-x-auto rounded-lg border border-border">
                  <table className="w-full text-[13px]">
                    <thead>
                      <tr className="bg-muted/60 text-left text-xs text-muted-foreground">
                        <th className="px-3 py-2 font-medium">File</th>
                        <th className="px-3 py-2 font-medium">Rule</th>
                        <th className="px-3 py-2 font-medium">Line</th>
                        <th className="px-3 py-2 font-medium">Reason</th>
                      </tr>
                    </thead>
                    <tbody className="divide-y divide-border">
                      {data.config.waivers.map((w, i) => (
                        <tr key={i}>
                          <td className="px-3 py-2 font-mono text-xs">{w.file}</td>
                          <td className="px-3 py-2 font-mono text-xs">{w.rule}</td>
                          <td className="px-3 py-2 text-xs">{w.line ?? "any"}</td>
                          <td className="px-3 py-2">{w.reason}</td>
                        </tr>
                      ))}
                    </tbody>
                  </table>
                </div>
              ) : (
                <div className="flex items-center gap-3 rounded-lg border border-dashed border-border px-4 py-4 text-[13px] text-muted-foreground">
                  <ShieldAlert className="size-4 shrink-0" />
                  No waivers — every error-severity smell blocks. Add exceptions to <code className="font-mono">cloudcostguard-waivers.yml</code>.
                </div>
              )}
              {data.waivers_yaml && <FileBlock name="cloudcostguard-waivers.yml" code={data.waivers_yaml} lang="yaml" />}
            </Section>

            <Section id="precommit" icon={<GitCommitHorizontal />} title="Pre-commit hook" subtitle="Scans the staged version of changed files">
              <ol className="space-y-2 text-[13px]">
                <Step n={1}>Install it in the repository you want to protect:</Step>
              </ol>
              <Command lines={data.precommit.install} />
              <ol className="space-y-2 text-[13px]" start={2}>
                <Step n={2}>
                  Commit as usual. Error-severity smells block the commit (exit 1) unless a waiver covers them; warnings are printed but allowed.
                </Step>
                <Step n={3}>See it block a known-bad snippet in a throwaway repo:</Step>
              </ol>
              <Command lines={[data.precommit.demo]} />
              {data.precommit.script && <FileBlock name="hooks/pre-commit" code={data.precommit.script} lang="shellscript" collapsed />}
            </Section>

            <Section id="mcp" icon={<Bot />} title="MCP server" subtitle="For Cursor, Claude Code and other MCP clients">
              <div className="overflow-x-auto rounded-lg border border-border">
                <table className="w-full text-[13px]">
                  <thead>
                    <tr className="bg-muted/60 text-left text-xs text-muted-foreground">
                      <th className="px-3 py-2 font-medium">Tool</th>
                      <th className="px-3 py-2 font-medium">Input</th>
                      <th className="px-3 py-2 font-medium">Output</th>
                    </tr>
                  </thead>
                  <tbody className="divide-y divide-border">
                    {data.mcp.tools.map((t) => (
                      <tr key={t.name}>
                        <td className="px-3 py-2 font-mono text-xs font-semibold">{t.name}</td>
                        <td className="px-3 py-2 text-xs">{t.input}</td>
                        <td className="px-3 py-2 font-mono text-xs">{t.output}</td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
              <FileBlock name=".cursor/mcp.json" code={data.mcp.cursor_json} lang="json" />
              <div>
                <p className="mb-2 text-xs font-medium text-muted-foreground">Claude Code</p>
                <Command lines={[data.mcp.claude_code]} />
              </div>
            </Section>

            <Section id="ci" icon={<GitPullRequest />} title="CI check" subtitle="GitHub Actions template">
              <p className="text-[13px] text-muted-foreground">
                Copy to <code className="font-mono text-foreground">{data.ci.target}</code> in the repository to check. It scans every pull request, posts one summary comment (updated on later pushes) and fails the check on error-severity smells.
              </p>
              {data.ci.yaml && <FileBlock name={data.ci.path} code={data.ci.yaml} lang="yaml" collapsed />}
            </Section>

            <Section id="repo-check" icon={<FolderGit2 />} title="Check a GitHub repository" subtitle={`${data.workflow_security.rules.length} security rules`}>
              <p className="text-[13px] text-muted-foreground">
                Paste a repository link to check its GitHub Actions workflows against every guardrail rule. Each issue shows the file, line, the fix and the official GitHub documentation it is based on.
              </p>
              <RepoGuardrailCheck />
            </Section>

            <Section id="security" icon={<ShieldCheck />} title="Workflow security" subtitle="this repository">
              <p className="text-[13px] text-muted-foreground">
                Our own workflows and the CI template are checked against these rules by the test suite; a workflow that breaks a workflow rule fails the tests.
              </p>
              <AuditResult
                workflows={data.workflow_security.files}
                repository={data.workflow_security.repository}
                summary={data.workflow_security.summary}
              />
            </Section>

          </div>
        </div>
        </>
      )}
    </div>
  );
}

function Pill({ icon, title, text }: { icon: ReactNode; title: string; text: string }) {
  return (
    <Card className="flex items-center gap-3 px-4 py-3.5">
      <div className="grid size-9 shrink-0 place-items-center rounded-lg bg-primary-soft text-primary [&_svg]:size-[18px]">{icon}</div>
      <div>
        <p className="text-sm font-semibold">{title}</p>
        <p className="text-xs text-muted-foreground">{text}</p>
      </div>
    </Card>
  );
}

function Section({ id, icon, title, subtitle, children }: { id: string; icon: ReactNode; title: string; subtitle?: string; children: ReactNode }) {
  return (
    <Card id={id} className="scroll-mt-20 p-5">
      <div className="mb-4 flex items-center gap-2.5">
        <span className="text-muted-foreground [&_svg]:size-4">{icon}</span>
        <h2 className="text-[15px] font-semibold tracking-tight">{title}</h2>
        {subtitle && <span className="truncate text-xs text-muted-foreground">· {subtitle}</span>}
      </div>
      <div className="space-y-4">{children}</div>
    </Card>
  );
}

function Item({ label, children }: { label: string; children: ReactNode }) {
  return (
    <div className="rounded-lg border border-border px-3.5 py-3">
      <dt className="mb-1.5 text-xs text-muted-foreground">{label}</dt>
      <dd>{children}</dd>
    </div>
  );
}

function Step({ n, children }: { n: number; children: ReactNode }) {
  return (
    <li className="flex gap-2.5">
      <span className="grid size-5 shrink-0 place-items-center rounded-full bg-muted text-[11px] font-semibold">{n}</span>
      <span className="pt-px">{children}</span>
    </li>
  );
}

function Command({ lines }: { lines: string[] }) {
  const text = lines.join("\n");
  return (
    <div className="group relative overflow-hidden rounded-lg border border-border">
      <CopyButton text={text} className="absolute top-2 right-2 z-10" />
      <CodeView code={text} lang="shellscript" annotate={false} showLineNumbers={false} wrap className="[&_code]:pr-20" />
    </div>
  );
}

function FileBlock({ name, code, lang, collapsed }: { name: string; code: string; lang: "yaml" | "json" | "shellscript"; collapsed?: boolean }) {
  const body = (
    <div className="overflow-hidden rounded-lg border border-border">
      <div className="flex items-center justify-between border-b border-border bg-muted/50 px-3 py-1.5">
        <span className="font-mono text-xs font-medium">{name}</span>
        <CopyButton text={code} />
      </div>
      <CodeView code={code} lang={lang} annotate={false} className="max-h-[420px]" />
    </div>
  );
  if (!collapsed) return body;
  return (
    <details className="group">
      <summary className="cursor-pointer text-[13px] font-medium text-primary hover:underline">Show {name}</summary>
      <div className="mt-2">{body}</div>
    </details>
  );
}
