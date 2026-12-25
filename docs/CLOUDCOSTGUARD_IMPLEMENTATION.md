# CloudSmell — Problem Statement & Implementation Guide
This document explains **what we are building**, **why**, and **what to implement step by step**. It is written in plain English so engineers, PMs, or new contributors can start work without prior context.
---
## 1. Problem statement
### The problem
Developers (and AI coding assistants) often write **application code** that talks to the cloud in wasteful ways. Examples:
- Calling S3 or DynamoDB **once per row** in a loop (N+1 pattern)
- **Scanning** a whole database instead of using a key or query
- **Not paginating** large list results
- Creating a **new cloud client on every request** (common in serverless)
- Using **sleep + polling** instead of built-in waiters or events

This code usually **works in tests** but causes:

- **Higher cloud bills** (more API calls, more read units, longer run time)
- **Slower apps** (extra network round trips, timeouts under load)
- **Reliability issues** (throttling, memory spikes)

**FinOps tools** (for example Infracost) mostly focus on **infrastructure as code** (Terraform, instance sizes). They do **not** deeply check **how your Java, C#, TypeScript, or Python app uses the cloud SDK**.

**AI assistants** make this worse because they often produce “tutorial-style” code that is correct but **not production-efficient**.

### What we want
Build **CloudSmell**: a system that
1. **Finds** these bad patterns in code (“cloud smells”)
2. **Measures** how bad they are (at least: number of cloud API calls in tests)
3. **Fixes** them with an LLM only when a fix is **proven** (tests pass + fewer API calls in a local emulator)
4. **Stops bad code early** via a pre-commit hook and an MCP server for coding agents
### Who this helps
- Teams using **Copilot, Claude, Cursor, or other AI** to write cloud app code
- **Platform / FinOps** teams who want engineering guardrails without blocking all merges
- **Researchers** who want to compare models on “does it write cheap, efficient cloud code?”
### What we are not building (out of scope for v1)
- Replacing AWS Cost Explorer or full company budgeting
- Production APM (Datadog-style live tracing)
- Guaranteed dollar-perfect cost prediction on every cloud service
---
## 2. Solution in one picture
The project has **three parts** that work together:
```
┌─────────────────────────────────────────────────────────────────┐
│  Part A: CloudSmellBench                                        │
│  ~100 realistic tasks → run LLMs → score with smell detector     │
└────────────────────────────┬────────────────────────────────────┘
                             │
┌────────────────────────────▼────────────────────────────────────┐
│  Part B: cloudsmell-polyglot (static analyzer)                  │
│  Rules for Java, C#, TypeScript, Python → list smells + locations │
└────────────────────────────┬────────────────────────────────────┘
                             │
┌────────────────────────────▼────────────────────────────────────┐
│  Part C: Emulator-verified fixer + Agent guardrail               │
│  LLM proposes fix → run tests on LocalStack/Azurite/etc.        │
│  Accept only if tests OK AND API call count goes down           │
│  Expose via CLI, pre-commit, MCP server                          │
└─────────────────────────────────────────────────────────────────┘
---
## 3. Definitions (simple)

| Term | Meaning |
|------|---------|
| **Cloud smell** | A code pattern that wastes cloud API usage or risks reliability (N+1, full scan, no pagination, etc.) |
| **cloudsmell-polyglot** | The static analysis engine that finds smells in multiple languages |
| **CloudSmellBench** | A dataset of tasks + tests used to score LLMs and regressions |
| **Oracle** | The rule that decides if a fix is good: tests pass + measured API calls decrease (or stay same with latency win, if we add that later) |
| **Emulator** | Local fake cloud: LocalStack (AWS), Azurite (Azure storage), Firestore emulator, etc. |
| **MCP server** | A small service that lets tools like Cursor call “scan my code” / “fix this smell” |
| **FinOps** | Financial operations for the cloud — managing and optimizing spend |

---
## 4. Cloud smell catalog (v1 — implement these first)
Each smell needs a **stable ID**, a **description**, and **detector rules per language**.
| ID | Smell name | What to detect (plain English) |
|----|------------|--------------------------------|
| CS-001 | N+1 cloud calls | Cloud SDK call inside a loop over items |
| CS-002 | Full scan | `scan` / unfiltered list on a large store when a key query exists |
| CS-003 | Missing pagination | List/query API used without handling `nextToken` / continuation |
| CS-004 | Client per call | New S3/Dynamo/Cosmos/etc. client created inside handler or loop |
| CS-005 | Billed sleep / poll | `sleep` or tight polling loop against cloud APIs instead of waiters/events |
| CS-006 | Chained calls | Many sequential calls that could be one batch API |

Start with **CS-001, CS-003, CS-004** in **Python** only; expand languages and IDs later.
---
## 5. What needs to be implemented
### Part A — CloudSmellBench (benchmark)
**Purpose:** Standard tasks so anyone can compare models and track regressions.
**Implement:**

1. **Task folder structure** for each task:
   - `prompt.md` — what the developer / LLM should implement (e.g. “Lambda that archives orders to S3”)
   - `starter/` — optional skeleton code
   - `tests/` — automated tests (functional correctness)
   - `emulator/` — docker-compose or scripts to start LocalStack (or other emulator)
   - `metadata.yaml` — language, cloud (aws/azure/gcp), expected services, smell IDs we care about

2. **Runner script** that:
   - Takes a model name or a completed code directory
   - Runs unit/integration tests against the emulator
   - Records **API call count** (from emulator trace or proxy)
   - Runs **cloudsmell-polyglot** and outputs smell counts
   - Writes a **JSON report** (pass/fail, smells, call count, timing)

3. **Pilot size:** 10 tasks (Python + LocalStack), then grow to 100 across 4 languages.

4. **Leaderboard (optional for v1):** Simple table: model → % tasks passing tests, avg smells, avg API calls.

**Done when:** A new engineer can run one command and get a report for task `001` with a submitted solution.
---
### Part B — cloudsmell-polyglot (static analyzer)

**Purpose:** Find smells without running the cloud.
**Implement:**
1. **Core library** (language: pick one host, e.g. Python or Rust; parsers per language):
   - Parse source files into AST
   - Match rules for CS-001 … CS-006
   - Output standard format:

```json
{
  "findings": [
    {
      "rule_id": "CS-001",
      "file": "handler.py",
      "line": 42,
      "message": "S3 put_object called inside for-loop",
      "severity": "error"
    }
  ]
}
```

2. **Per-language plugins:**
   - **Python:** boto3, boto3 resource, aws-lambda patterns
   - **TypeScript:** `@aws-sdk/*`, common Azure SDK patterns
   - **Java:** AWS SDK v2, Azure SDK
   - **C#:** AWS SDK, Azure Cosmos SDK

3. **CLI:** `cloudsmell scan ./src` → exit code 1 if errors (for CI).

4. **Mapping doc:** For each rule, note overlap with public detectors (e.g. Amazon Q detector names) so we do not claim credit for rules we did not write.

**Done when:** CLI finds CS-001 in a known bad sample repo and stays quiet on a known good sample.
---
### Part C — Emulator oracle (verify fixes)

**Purpose:** Only accept an LLM fix when we have **evidence** it improved efficiency.
**Implement:**
1. **Instrumentation layer** (pick one approach for v1):
   - LocalStack App Inspector / operation log, or
   - HTTP proxy in front of emulator, or
   - SDK middleware hooks in test runs
2. **Oracle function:**
```
before = run_tests_and_count_calls(code_before)
after  = run_tests_and_count_calls(code_after)

accept_fix = (after.tests_pass) AND (after.call_count < before.call_count)
```
3. **Fixer workflow:**
   - Input: file path + list of findings
   - Call LLM with smell context + small code slice
   - Apply patch in temp directory
   - Run oracle; if reject, retry up to N times with failure reason

4. **Store evidence:** Save before/after call counts in report (for PR comments or research).

**Done when:** A bad N+1 file is auto-fixed to a batched version, tests pass, call count drops, without human editing.
---
### Part D — Agent guardrail (MCP + pre-commit)
**Purpose:** Let humans and AI agents catch issues before merge.
**Implement:**
1. **Pre-commit hook:**
   - On staged files, run `cloudsmell scan`
   - Optional: run quick emulator tests if task definition exists in repo
   - Block commit on `severity: error` unless waiver file documents exception

2. **MCP server** with tools such as:
   - `cloudsmell_scan` — paths → findings JSON
   - `cloudsmell_explain` — rule_id → plain English + fix hint
   - `cloudsmell_fix` (optional) — path + rule_id → runs fixer + oracle, returns diff if accepted

3. **Config file** `.cloudcostguard.yml`:
   - Enabled rules
   - Emulator command
   - LLM endpoint (for fixer, optional)
   - Waiver paths

4. **CI job** (GitHub Actions template):
   - `cloudsmell scan` on PR
   - Comment smell summary on PR

**Done when:** Cursor (or any MCP client) can call scan on a workspace; pre-commit blocks a known-bad snippet.
---
## 6. Execution steps (order of work)
Follow this order to reduce risk. Each phase has a clear “exit criteria.”
### Phase 0 — Proof (8–12 weeks, small team)
| Step | Action | Exit criteria |
|------|--------|----------------|
| 0.1 | Write smell catalog v0.1 (CS-001, CS-003, CS-004) | Doc approved, examples for good/bad code |
| 0.2 | Implement Python detectors only | CLI works on 2 sample repos |
| 0.3 | Create **3** benchmark tasks + LocalStack compose | Tests pass on golden solution |
| 0.4 | Implement call counting on those 3 tasks | Number is stable across runs |
| 0.5 | Manual LLM run on 3 tasks, record smells + calls | Spreadsheet or JSON leaderboard |

### Phase 1 — MVP product (next ~4–5 months)

| Step | Action | Exit criteria |
|------|--------|----------------|
| 1.1 | 25–30 tasks, Python + TypeScript detectors | Benchmark runner in CI |
| 1.2 | Automated fixer + oracle on CS-001 only | 70%+ success on pilot set |
| 1.3 | Pre-commit + GitHub Action | Demo repo shows blocked commit |
| 1.4 | MCP server (scan + explain) | Works in Cursor with config doc |

### Phase 2 — Full vision (12+ months, parallel workstreams)

| Step | Action | Exit criteria |
|------|--------|----------------|
| 2.1 | Java + C# detectors | Parity with Python rule IDs |
| 2.2 | ~100 tasks, AWS + Azure emulators where needed | Public benchmark tarball |
| 2.3 | MCP fix tool behind feature flag | Documented safety limits |
| 2.4 | Publish benchmark paper / site | Model comparison table live |

---

## 7. Repository layout (suggested)

Anyone cloning the repo should see:

```
CloudSmell/
├── docs/
│   └── CLOUDCOSTGUARD_IMPLEMENTATION.md   # this file
├── smells/
│   └── catalog.yaml                       # rule IDs and docs
├── cloudsmell_polyglot/                   # analyzer source
├── bench/
│   ├── tasks/                             # task001, task002, ...
│   └── runner/                            # benchmark runner
├── oracle/                                # emulator + call counter + fixer
├── mcp-server/                            # MCP tools
├── hooks/                                 # pre-commit script
└── examples/                              # bad/good sample apps
```

---

## 8. Roles (who does what)

| Role | Responsibilities |
|------|------------------|
| **Static analysis engineer** | AST rules, polyglot parsers, false positive tuning |
| **Cloud / DevOps engineer** | LocalStack, Azurite, CI, docker, flaky test fixes |
| **Benchmark curator** | Write prompts, tests, golden solutions, task metadata |
| **ML / integrations** | LLM fixer prompts, MCP server, agent docs |
| **PM / tech lead** | Smell priority, scope per phase, success metrics |

One person can wear multiple hats in Phase 0.

---

## 9. Success metrics

| Metric | Phase 0 target | Later target |
|--------|----------------|--------------|
| Tasks in benchmark | 3 → 10 | 100 |
| Languages with detectors | Python | Python, TS, Java, C# |
| False positive rate on sample corpus | &lt; 20% on agreed samples | &lt; 10% |
| Fixer accept rate (oracle) | Measure baseline | Improve over baseline |
| API call reduction on fixed tasks | Any proven drop | Median % drop published |

---

## 10. Risks and how we handle them

| Risk | Mitigation |
|------|------------|
| Emulator ≠ real AWS | Document gaps; use oracle for **relative** before/after, not absolute dollars |
| Call count ≠ real cost | Add optional simple **cost proxy** table later (per-operation weight) |
| LLM fix breaks behavior | Tests required; never merge on smell-only fix |
| Too many false positives | Start with high-confidence rules; waivers in config |
| SDK churn breaks tasks | Pin SDK versions in task metadata; quarterly maintenance |

---

## 11. Open decisions (fill in before Phase 1)

- [ ] Primary language for the analyzer host (Python vs Rust vs TypeScript)
- [ ] v1 cloud: AWS only vs AWS + Azure
- [ ] Fixer: always local LLM vs API (and which models for bench)
- [x] Brand name: CloudSmell
- [ ] License: open source benchmark + proprietary MCP (if any)

---

## 12. One-sentence summary for stakeholders

**CloudSmell helps teams stop AI and human developers from shipping cloud application code that silently burns money and performance, by detecting “cloud smells,” proving fixes with local emulators, and plugging into git hooks and coding agents.**

---

*Last updated: 2026-03-22. Owner: fill in name/team.*

