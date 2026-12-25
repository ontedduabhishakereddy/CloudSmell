export type Severity = "error" | "warning";

export interface Finding {
  rule_id: string;
  file: string;
  line: number;
  message: string;
  severity: Severity;
}

export interface SourceFile {
  path: string;
  content: string;
}

export interface ScanResult {
  findings: Finding[];
  summary: {
    files_scanned: number;
    errors: number;
    warnings: number;
    total: number;
    blocked: boolean;
    exit_code: number;
    /** Findings excluded by cloudcostguard-waivers.yml (not counted above). */
    waived?: number;
  };
  scanned: string[];
  skipped: { path: string; reason: string }[];
  /** Findings matched by a waiver, with its reason and index in `waivers`. */
  waived?: (Finding & { reason: string; waiver: number })[];
  /** Entries of cloudcostguard-waivers.yml at the root of the scanned files. */
  waivers?: WaiverEntry[];
  /** Whether the scanned files include a .cloudcostguard.yml at the root. */
  has_config?: boolean;
  /** Set for GitHub scans. */
  repository?: {
    owner: string;
    repo: string;
    ref: string | null;
    folder: string | null;
    commit: string | null;
    url: string;
    truncated: boolean;
    /** Fork status (needed to raise a pull request); null = could not be checked. */
    fork: boolean | null;
    parent: string | null;
    default_branch: string | null;
  };
  /** Set for GitHub scans: the repository's GitHub Actions workflows checked against the guardrail rules. */
  guardrails?: {
    workflows: WorkflowFileAudit[];
    repository: WorkflowIssue[];
    summary: WorkflowAuditSummary;
    files: Record<string, string>;
  };
}

export interface WaiverEntry {
  file: string;
  rule: string;
  line: number | null;
  reason: string;
}

/** The user's verdict on a finding; ratings give the accuracy %. */
export type Verdict = "correct" | "false_positive";

export interface FindingRef {
  key: string;
  file: string;
  line: number;
  rule_id: string;
}

export type ChatAction =
  | { type: "rate"; verdict: Verdict | "clear"; findings: FindingRef[] }
  | { type: "exclude"; reason: string; waivers: WaiverEntry[]; findings: FindingRef[] }
  | { type: "include"; waivers: WaiverEntry[] }
  /** The agent proposes generating fixes; nothing runs until the user presses Confirm. */
  | { type: "fix"; reason: string; findings: number; by_rule: Record<string, number>; files: number }
  /** The agent scanned a GitHub repository; the page loads it (result is dropped once loaded). */
  | { type: "scan_loaded"; url: string; result?: GitHubScanResult; label?: string };

export interface ChatReply {
  reply: string;
  actions: ChatAction[];
  usage: { input_tokens: number; output_tokens: number; total_tokens: number; calls: number };
  accuracy: { rated: number; correct: number; false_positive: number; unrated: number; percent: number | null };
  /** Analysis id of the scan the answer is about (audit trail). */
  analysis?: string | null;
}

/** A GitHub scan also returns the source of every file with findings. */
export interface GitHubScanResult extends ScanResult {
  files: SourceFile[];
}

export interface Rule {
  id: string;
  name: string;
  status: "active" | "planned";
  severity: Severity | null;
  languages: string[];
  description: string | null;
  detection: string | null;
  fix_hint: string | null;
  limitations: string | null;
  examples: { bad: string | null; good: string | null } | null;
  mapping: {
    summary?: { prior_detector: string; what_we_add: string };
    markdown?: string;
  } | null;
}

export interface Sample {
  id: string;
  description: string;
  files: SourceFile[];
}

export class ApiError extends Error {
  constructor(public status: number, message: string) {
    super(message);
  }
}

async function request<T>(path: string, init?: RequestInit): Promise<T> {
  let res: Response;
  try {
    res = await fetch(`/api${path}`, {
      ...init,
      headers: { "Content-Type": "application/json", ...(init?.headers ?? {}) },
    });
  } catch {
    throw new ApiError(0, "Can't reach the CloudCostGuard API. Start it with: ccg-web (port 8787)");
  }
  if (!res.ok) {
    let detail = res.statusText;
    try {
      const body = await res.json();
      detail = typeof body.detail === "string" ? body.detail : JSON.stringify(body.detail ?? body);
    } catch {
      /* not JSON */
    }
    throw new ApiError(res.status, detail || `Request failed (${res.status})`);
  }
  return res.json() as Promise<T>;
}

export const api = {
  health: () => request<{ status: string; version: string; languages: string[] }>("/health"),
  rules: () => request<{ version: string; rules: Rule[] }>("/rules"),
  rule: (id: string) => request<Rule>(`/rules/${encodeURIComponent(id)}`),
  samples: () => request<{ samples: Sample[] }>("/samples"),
  scan: (files: SourceFile[]) =>
    request<ScanResult>("/scan", { method: "POST", body: JSON.stringify({ files }) }),
  scanGithub: (url: string) =>
    request<GitHubScanResult>("/scan/github", { method: "POST", body: JSON.stringify({ url }) }),
  chat: (body: {
    messages: { role: "user" | "assistant"; content: string }[];
    files: SourceFile[];
    ratings: Record<string, Verdict>;
    fix_job_id?: string | null;
  }) =>
    request<ChatReply>("/chat", { method: "POST", body: JSON.stringify(body) }),
  applyWaivers: (body: { files: SourceFile[]; add?: WaiverEntry[]; remove?: WaiverEntry[] }) =>
    request<{ path: string; content: string; count: number }>("/waivers/apply", { method: "POST", body: JSON.stringify(body) }),
};

// ---------- Phase 2 + 3 ----------

export type SolutionKind = "golden" | "naive" | "starter" | "custom";


export type JobStatus = "queued" | "running" | "done" | "failed";
export interface Job<T = unknown> {
  id: string;
  kind: "run" | "oracle" | "fix" | "model-run" | "autofix" | "publish";
  title: string;
  params: Record<string, unknown>;
  status: JobStatus;
  created: string;
  started: string | null;
  finished: string | null;
  log: { at: string; message: string }[];
  error: string | null;
  elapsed_seconds: number | null;
  result?: T | null;
}

export interface Guardrails {
  config: {
    path: string | null;
    enabled_rules: string[] | null;
    emulator: string;
    endpoint: string | null;
    llm: { provider: string; model: string | null; api_key_env: string; base_url: string | null; max_attempts: number };
    waivers: { file: string; rule: string; line: number | null; reason: string; source: string }[];
  } | null;
  config_error: string | null;
  config_yaml: string | null;
  waivers_yaml: string | null;
  precommit: { script: string | null; install: string[]; demo: string };
  mcp: { tools: { name: string; input: string; output: string }[]; command: string; cursor_json: string; claude_code: string };
  ci: { path: string; target: string; yaml: string | null };
  workflow_security: {
    rules: GuardrailRule[];
    files: WorkflowFileAudit[];
    repository: WorkflowIssue[];
    summary: WorkflowAuditSummary;
    dependabot: boolean;
  };
}

export interface GuardrailRule {
  id: string;
  title: string;
  severity: "error" | "warning";
  scope: "workflow" | "repository";
  why: string;
  fix: string;
  docs: string[];
}

export interface WorkflowIssue {
  rule_id: string;
  title: string;
  severity: "error" | "warning";
  message: string;
  job: string | null;
  line: number | null;
  docs: string[];
  path?: string;
}

export interface WorkflowFileAudit {
  path: string;
  ok: boolean;
  issues: WorkflowIssue[];
}

export interface WorkflowAuditSummary {
  workflows: number;
  compliant_workflows: number;
  issues: number;
  errors: number;
  warnings: number;
  by_rule: Record<string, number>;
  rules_checked: number;
}

export interface RepoGuardrailAudit {
  /** Same shape as a scan's repository, so its fixes can be committed and raised as a pull request. */
  target: NonNullable<ScanResult["repository"]>;
  files: Record<string, string>;
  workflows: WorkflowFileAudit[];
  repository: WorkflowIssue[];
  summary: WorkflowAuditSummary;
}

const post = <T,>(path: string, body: unknown) => request<T>(path, { method: "POST", body: JSON.stringify(body) });

export const benchApi = {
  job: <T,>(id: string) => request<Job<T>>(`/jobs/${encodeURIComponent(id)}`),
  guardrails: () => request<Guardrails>("/guardrails"),
  guardrailsGithub: (url: string) => post<RepoGuardrailAudit>("/guardrails/github", { url }),
};

// ---------- Phase 2 (client spec): Fix All Errors & Warnings ----------

export type IssueStatus = "pending" | "fixing" | "fixed" | "not_fixed";
export type FileFixStatus = "pending" | "fixing" | "fixed" | "partial" | "failed" | "skipped";

export interface FixIssue {
  id: number;
  file: string;
  line: number;
  rule_id: string;
  message: string;
  severity: Severity;
  status: IssueStatus;
  /** Not fixed: why. Fixed (workflow fixes): a note to check, e.g. a major version upgrade. */
  reason: string | null;
  job?: string | null;
}

export interface FileFix {
  path: string;
  original: string;
  status: FileFixStatus;
  attempts: number;
  message: string | null;
  fixed: string | null;
  diff: string;
}

export interface AutoFixResult {
  /** The agent's view: Finding → Rationale → Proposed diff → Verification (cloud cost fixes, Dec 2026). */
  agent_report?: AgentReport;
  prompt_version?: string;
  files: FileFix[];
  issues: FixIssue[];
  current: string | null;
  done: boolean;
  message: string | null;
  verification: "rescan" | "guardrails";
  /** "guardrails": GitHub Actions workflow fixes (exact edits, no LLM); absent for cloud cost fixes. */
  kind?: "guardrails";
  /** Workflow fixes: the whole repository audited before and after the changes. */
  recheck?: { before: WorkflowAuditSummary; after: WorkflowAuditSummary } | null;
  timeout_minutes?: number;
  summary: { total: number; fixed: number; not_fixed: number; pending: number; files_changed: number };
  model: string | null;
  label: string | null;
  repository: ScanResult["repository"] | null;
  /** Tokens the provider reported for this run (absent in results saved before Dec 2026). */
  usage?: { input_tokens: number; output_tokens: number; reasoning_tokens: number; total_tokens: number; calls: number } | null;
}

export const fixApi = {
  start: (body: {
    files: SourceFile[];
    label?: string;
    repository?: ScanResult["repository"] | null;
    waivers_edited?: boolean;
    surface?: "web" | "chat";
    /** Findings the user removed from this fix (✕ on a finding); left as they are. */
    skip?: { file: string; line: number; rule_id: string }[];
  }) =>
    post<Job<AutoFixResult>>("/fix", body),
  downloadUrl: (jobId: string) => `/api/fix/${encodeURIComponent(jobId)}/download`,
  /** Fix GitHub Actions guardrail findings; the job is followed on the Fix page like Fix All. */
  workflows: (body: {
    files: Record<string, string>;
    repository?: ScanResult["repository"] | null;
    label?: string;
    timeout_minutes?: number;
    codeowners?: string;
    /** Findings the user removed from this fix (✕ on a finding); left as they are. */
    skip?: { file: string; line: number; rule_id: string }[];
  }) => post<Job<AutoFixResult>>("/guardrails/fix", body),
  /** Add the CODEOWNERS entry to a finished workflow fix once the code owner is known (no new run). */
  codeownersSuggestion: (jobId: string) =>
    request<{ owner: string | null; source: string | null }>(`/guardrails/fix/${encodeURIComponent(jobId)}/codeowners-suggestion`),
  codeowners: (jobId: string, codeowners: string) =>
    post<AutoFixResult>(`/guardrails/fix/${encodeURIComponent(jobId)}/codeowners`, { codeowners }),
};

// ---------- Phase 3 (client spec): commit, push & pull request ----------

export interface PrPlan {
  selection_digest?: string;
  ready: boolean;
  user: string | null;
  token_scopes: string | null;
  mode: "fork" | "same-repo" | null;
  head_repo: string | null;
  head_url: string | null;
  base_repo: string | null;
  base_branch: string | null;
  commit: string | null;
  errors: string[];
  warnings: string[];
  suggested: { branch: string; commit_message: string; pr_title: string; pr_body: string } | Record<string, never>;
  files: string[];
}

export type PublishStepStatus = "pending" | "running" | "done" | "failed" | "manual" | "skipped";

export interface PublishResult {
  steps: { id: string; label: string; status: PublishStepStatus; detail: string | null }[];
  done: boolean;
  pushed: boolean;
  message: string | null;
  pr_message: string | null;
  branch_url: string | null;
  commit_url: string | null;
  pr_url: string | null;
  manual: {
    compare_url: string;
    repository_url: string;
    head: string;
    base: string;
    title: string;
    body: string;
    steps: string[];
    reason?: string;
  } | null;
  error: string | null;
  head_repo: string;
  base_repo: string;
  base_branch: string;
  branch: string;
  files: string[];
  pr_title?: string;
  pr_body?: string;
}

export interface PublishBody {
  scan_id?: string;
  additional_fix_id?: string;
  selection_digest?: string;
  fix_job_id: string;
  token?: string;
  fork_url?: string;
  approved: boolean;
  base_branch?: string;
  branch: string;
  commit_message: string;
  pr_title: string;
  pr_body: string;
  create_pr: boolean;
}

export const prApi = {
  config: () => request<{ server_token: boolean }>("/pr/config"),
  prepare: (body: Pick<PublishBody, "fix_job_id" | "additional_fix_id" | "scan_id" | "token" | "fork_url">) => post<PrPlan>("/pr/prepare", body),
  publish: (body: PublishBody) => post<Job<PublishResult>>("/pr/publish", body),
};

export const SOLUTION_LABELS: Record<SolutionKind, string> = {
  golden: "Golden",
  naive: "Naive",
  starter: "Starter",
  custom: "Your code",
};

// ---------- AI agent (client spec "AI Agent", Dec 2026) ----------

/** A measured figure with how it was measured (oracle/agent/reliability.py). */
export interface Measure {
  name: string;
  numerator: number;
  denominator: number;
  meaning: string;
  method: string;
  source: string;
  scope: string;
  percent: number | null;
}

export interface DetectionReliability {
  available: boolean;
  reason?: string;
  rule?: Measure;
  rule_language?: Measure;
  best?: "rule" | "rule_language";
  note?: string | null;
  context?: Measure;
}

export interface FixReliability {
  available: boolean;
  reason?: string;
  model?: string;
  date?: string;
  condition?: string;
  tests_pass?: Measure;
  broke?: { count: number; of: number; meaning: string };
  api_calls?: { before: number; after: number; meaning: string };
  rule?: Measure;
  rule_language?: Measure;
  limits?: string;
  note?: string | null;
}

/** One simple accuracy line: "a ÷ b = p%" and what it means (oracle/agent/accuracy.py). */
export interface AccuracyLine {
  label: string;
  numerator: number | null;
  denominator: number | null;
  percent: number | null;
  formula: string | null;
  text: string;
  /** Set when there is no number: "manual" (fixed by hand) or "no_data". */
  kind?: "manual" | "no_data";
}

export interface AccuracyMetric {
  name: string;
  formula: string;
  based_on: string;
  source: string;
}

export interface CardAccuracy {
  scan: AccuracyLine[];
  fix: AccuracyLine[];
  metrics: AccuracyMetric[];
  by: string;
}

export interface AgentCard {
  id: string | null;
  /** "code": cloud cost rule (AI fix); "guardrail": GitHub Actions rule (exact edit, no AI). */
  kind?: "code" | "guardrail";
  rule_id: string;
  rule_name: string | null;
  severity: Severity;
  file: string;
  line: number;
  message: string;
  language: string | null;
  finding: {
    summary: string;
    /** What the AI Agent shows, in one sentence. */
    shows?: string;
    /** On what basis it was found. */
    basis?: string;
    evidence: {
      call?: string;
      context?: string;
      loop_line?: number | null;
      snippet: { start: number; end: number; line: number; lines: { n: number; text: string }[] } | null;
      test_code: boolean;
      detection: string | null;
      limitations: string | null;
      source: string;
    };
  };
  rationale: {
    why: string | null;
    short_why?: string | null;
    impact_short?: Partial<Record<"cost" | "latency" | "throttling" | "reliability", string>>;
    source?: string;
    source_links?: string[];
    impact: Partial<Record<"cost" | "latency" | "throttling" | "reliability", string>>;
    service: { name: string; billing: string | null; pricing: string | null } | null;
    test_code_note: string | null;
  };
  remediation: {
    action: string;
    steps: string[];
    batch: { api: string | null; limit: number | null; partial?: string; saves?: string; docs?: string; note?: string } | null;
    basis: string;
    when_to_waive: string | null;
    auto?: boolean;
    by?: string;
  };
  production_impact: { expected: string[]; risks: string[]; checks: string[]; disclaimer: string };
  reliability: { detection: DetectionReliability; fix: FixReliability };
  accuracy?: CardAccuracy;
}

export interface AgentAnalysis {
  id: string;
  created_at: string;
  analyzer_version: string;
  knowledge_version: string;
  flow: string[];
  summary: { findings: number; by_rule: Record<string, number>; in_test_code: number; waived: number; files_scanned: number | null; skipped: number };
  cards: AgentCard[];
  detection_source: string;
}

export interface VerificationCheck {
  name: string;
  status: "passed" | "failed" | "not_run" | "measured" | "not_measured";
  summary: string;
  [k: string]: unknown;
}

export interface FileVerification {
  status: "passed" | "failed" | "not_verified";
  summary: string;
  checks: VerificationCheck[];
}

export interface AgentReportItem {
  issue: number;
  file: string;
  line: number;
  rule_id: string;
  status: "fixed" | "not_fixed" | "pending" | "fixing";
  kind?: AgentCard["kind"];
  rule_name?: string | null;
  message?: string;
  accuracy?: CardAccuracy;
  finding: AgentCard["finding"];
  rationale: AgentCard["rationale"];
  remediation: AgentCard["remediation"];
  production_impact: AgentCard["production_impact"];
  reliability: AgentCard["reliability"];
  diff: string;
  explanation: { ai: string[]; source: string | null; expected_change: string } | null;
  not_fixed_reason: string | null;
  verification: FileVerification | null;
}

export interface AgentReport {
  flow: string[];
  items: AgentReportItem[];
  files: Record<string, FileVerification>;
  summary: { passed: number; failed: number; not_verified: number };
  model: string | null;
  prompt_version: string | null;
  kind?: "guardrails";
}

export interface AgentOverview {
  scope: {
    languages: { language: string; sdks: string }[];
    rules: { id: string; name: string; status: string; severity: string | null; languages?: string[] }[];
    [k: string]: unknown;
  };
  llm_data: { sent: string[]; not_sent: string[]; where?: string | string[]; kept?: string | string[] };
  reliability: {
    detection: Record<string, unknown> & { overall?: Measure; test_code?: Measure; non_test_code?: Measure; regression?: Measure | null };
    fix: Record<string, unknown>;
    principles: string[];
  };
  flow: string[];
  approval: string[];
}

export interface AuditEntry {
  id: string;
  at: string;
  event: "recommendation" | "fix_proposed" | "verification" | "approval" | "chat" | string;
  analysis: string | null;
  file: string | null;
  line: number | null;
  rule_id: string | null;
  model: string | null;
  provider: string | null;
  prompt_version: string | null;
  analyzer_version: string;
  knowledge_version: string;
  detail: Record<string, unknown>;
}

export const agentApi = {
  analyze: (files: SourceFile[]) => post<AgentAnalysis & { scan_summary: ScanResult["summary"] }>("/agent/analyze", { files }),
  overview: () => request<AgentOverview>("/agent/overview"),
  guardrails: (files: Record<string, string>) =>
    post<{ cards: AgentCard[]; summary: WorkflowAuditSummary | null }>("/agent/guardrails/analyze", { files }),
  report: (jobId: string) => request<AgentReport>(`/agent/fix/${encodeURIComponent(jobId)}/report`),
  audit: (params: { analysis?: string; file?: string; rule_id?: string; event?: string; fix_job?: string; limit?: number } = {}) => {
    const q = new URLSearchParams(Object.entries(params).filter(([, v]) => v != null && v !== "").map(([k, v]) => [k, String(v)]));
    return request<{ entries: AuditEntry[]; count: number; path: string }>(`/agent/audit${q.size ? `?${q}` : ""}`);
  },
};

// ---------- History: every scan, its fixes and its pull request ----------

export type FixKind = "code" | "guardrails";
export type FixSelection = FixKind | "both";
export interface FixOperation {
  selection: FixSelection;
  jobs: Partial<Record<FixKind, string>>;
  errors: Partial<Record<FixKind, string>>;
}

export interface HistoryFix {
  operation?: string;
  selection?: FixSelection;
  status?: string;
  error?: string;
  job_id: string;
  kind: "code" | "guardrails";
  at: string;
  done?: boolean;
  summary?: AutoFixResult["summary"];
  verification?: AgentReport["summary"];
}

export interface HistoryPr {
  additional_fix_id?: string | null;
  url: string | null;
  title: string | null;
  branch: string | null;
  fix_job_id: string | null;
  at: string;
}

export interface HistoryEntry {
  operations?: Record<string, FixOperation>;
  id: string;
  at: string;
  label: string;
  repository: string | null;
  summary: ScanResult["summary"] | null;
  guardrails: { issues: number | null; errors: number | null } | null;
  fixes: HistoryFix[];
  pr: HistoryPr | null;
}

export const historyApi = {
  start: (scan: string, operation: string, body: {
    selection: FixSelection;
    code?: Parameters<typeof fixApi.start>[0];
    guardrails?: Parameters<typeof fixApi.workflows>[0];
  }) => request<FixOperation>(`/history/${encodeURIComponent(scan)}/operations/${encodeURIComponent(operation)}`,
    { method: "PUT", body: JSON.stringify(body) }),
  list: () => request<{ entries: HistoryEntry[] }>("/history"),
  get: (id: string) =>
    request<{ id: string; at: string; label: string; files: SourceFile[]; result: GitHubScanResult; fixes: HistoryFix[]; pr: HistoryPr | null }>(
      `/history/${encodeURIComponent(id)}`,
    ),
  save: (body: { label: string; files: SourceFile[]; result: ScanResult }) => post<{ id: string; at: string }>("/history", body),
  patch: (id: string, body: { fix?: { job_id: string; kind: "code" | "guardrails" }; pr?: Omit<HistoryPr, "at"> }) =>
    request<{ id: string }>(`/history/${encodeURIComponent(id)}`, { method: "PATCH", body: JSON.stringify(body) }),
  remove: (id: string) => request<{ deleted: string }>(`/history/${encodeURIComponent(id)}`, { method: "DELETE" }),
};
