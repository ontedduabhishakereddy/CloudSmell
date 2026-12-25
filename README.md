# CloudSmell

CloudSmell finds application code that wastes cloud API calls ("cloud
smells"), fixes it with an LLM, and raises a Pull Request with the fixes. It
also measures the waste on a benchmark and stops it before merge (pre-commit
hook, CI, MCP server for coding agents). See
[docs/CLOUDCOSTGUARD_IMPLEMENTATION.md](docs/CLOUDCOSTGUARD_IMPLEMENTATION.md)
for the original problem statement.

## Deliverables

All project deliverables live directly in the repository root:

| File | Description |
|------|-------------|
| [Demo_Video.mp4](Demo_Video.mp4) | Walkthrough demo video of CloudSmell in action |
| [CloudSmell-Walkthrough.pptx](CloudSmell-Walkthrough.pptx) | Presentation deck walking through the architecture and workflow |
| [Documentation.md](Documentation.md) | Plain-language overview, uses, benefits, and reading scan results |
| [SETUP.md](SETUP.md) | Step-by-step beginner setup guide for Windows and Mac |
| [clouds.py](clouds.py) | Standalone Cloud Tests demo script (runs against the local server) |

## Status

The product workflow, in the three phases the client asked for:

| Phase | Scope | Status |
|-------|-------|--------|
| 1. Scan | Find cloud smells in Python, TypeScript, Java and C# code: files, folders or a GitHub repository URL; fork guidance for Pull Requests | Done |
| 2. Fix | "Fix All Errors & Warnings" with an LLM, live progress per issue, review of every change; nothing is committed | Done; verified with Claude Opus 5.5 (16 of 16 issues fixed on a test repository) |
| 3. Commit & Pull Request | After explicit approval: commit to a new branch, push to the user's fork (or own repository), open the Pull Request, or give the steps to open it by hand | Done; verified on GitHub (fork → Pull Request → merged) |

Also built, from the implementation guide: the smell catalog, the 25-task
benchmark with API call counting and the oracle, the benchmark CI job, the
pre-commit hook, the MCP server and the PR-comment CI template. Not yet run:
the benchmark on LocalStack (needs `LOCALSTACK_AUTH_TOKEN`; everything is
verified on moto) and the LLM leaderboard run.

## Quick start

Requires Python 3.10+.

```bash
python -m venv .venv
.venv/bin/pip install -e ".[dev,bench,llm,mcp]"

.venv/bin/cloudsmell scan examples/bad_app               # JSON output, exit code 1
.venv/bin/cloudsmell scan examples/good_app              # {"findings": []}, exit code 0
.venv/bin/cloudsmell scan examples/bad_app --format text # human-readable
.venv/bin/cloudsmell scan examples/ts_bad_app            # TypeScript (AWS SDK v3 + Azure)
.venv/bin/cloudsmell scan examples/java_bad_app          # Java (AWS SDK v2 + Azure)
.venv/bin/cloudsmell scan examples/cs_bad_app            # C# (AWS SDK for .NET + Azure Cosmos DB)

.venv/bin/pytest
```

## Scan → Fix → Pull Request

The main workflow runs in the web UI (`ccg-web`, see [Web UI](#web-ui) for
setup). Configure the LLM first: `ANTHROPIC_API_KEY` in `.env` (see
[LLM settings](#llm-settings)).

### 1. Scan

**Scan** page → **GitHub** → paste the repository URL → **Scan repository**
(Samples, Upload and Paste work too, but only a GitHub scan can go on to a
Pull Request).

To raise a Pull Request on someone else's repository, **fork it on GitHub
first and scan your fork's URL**. The results say whether the scanned
repository is a fork; for your own repository no fork is needed.

### 2. Fix

On the scan results, click **Fix All Errors & Warnings**. The **Fix** page
shows live progress: each issue is *Waiting*, *Fixing…*, *Fixed* or
*Could not fix* (with the reason), with an overall progress bar.

For each file with findings, the LLM gets the whole file, the smells found in
it and each rule's fix hint, and returns the whole file. An attempt only
counts when:

1. the file still parses (Python's parser, or tree-sitter for TypeScript), and
2. a re-scan shows which smells are gone, and **no new smell** was added.

A rejected attempt is retried with the reason (for example the line of a
syntax error or the new smell), up to `llm.max_attempts` times (default 3);
the best attempt is kept. Issues that could not be fixed are listed with the
reason; nothing is dropped silently.

When it finishes: *"All possible fixes have been applied. Your code is ready
to commit!"* Review every change under **Review changes** (diff, fixed file,
original), or **Download fixed files** as a zip. Nothing is committed or
pushed in this step.

> Fixes are checked by re-scanning, not by running tests (an arbitrary
> repository has no tests we can run). A fix can remove the smell and still
> change behaviour, for example by dropping items past a batch limit, so
> review every change before committing. Benchmark tasks keep the stronger
> check: tests pass and API calls drop (see [Fixer](#fixer-llm-verified-by-the-oracle)).

Finished fix results are saved in `.ccg-data/fix-results/`, so a server
restart does not lose them.

### 3. Commit & Pull Request

At the bottom of the Fix page, click **Proceed for PR** and confirm. The
**Pull request** page then asks for the details:

1. **Connect to GitHub.** Enter your fork's URL (leave it empty for your own
   repository) and a GitHub token, then **Check access**. It checks the token,
   push access, that your fork is a fork of the scanned repository and has the
   scanned commit, and the target branch; nothing is written.
2. **Details.** New branch name, target branch, commit message, Pull Request
   title and description, all filled in from the fixes and editable.
3. **Raise PR.** A confirmation lists exactly what will happen; confirm it
   to start. When it is done the page shows a green tick, the PR link, its
   title, branch and description; the PR is also added to History.

The steps then run with live status: check access → commit the fixed files →
push the branch → create the Pull Request. The fixed files become **one
commit on top of the scanned commit**, and the branch is created only after
that commit exists, so a failure before the push leaves nothing in the
repository. No existing branch is changed and nothing is merged.

| Case | Branch is pushed to | Pull Request goes into |
|------|---------------------|------------------------|
| Fork (`your-name/repo`, a fork of `owner/repo`) | your fork | `owner/repo`, its default branch |
| Your own repository (no fork URL) | the repository | the same repository's default branch |

If the Pull Request cannot be created automatically (token type, permissions),
the branch is still pushed and the page shows *"Your changes are pushed and
ready. Follow the provided steps to raise your Pull Request."* with a link
that opens GitHub's Pull Request page with both branches selected, plus the
title and description to copy.

**GitHub token:** create a classic token with the `repo` scope at
<https://github.com/settings/tokens/new?scopes=repo&description=CloudSmell>,
logged in as the account that owns the fork. Classic tokens can open Pull
Requests on other people's repositories; fine-grained tokens often cannot (the
manual fallback then applies). The token is used for that request only: it is
never saved, logged or returned. Alternatively set `GITHUB_TOKEN` in `.env`
and leave the field empty.

If the target branch has new commits since the scan, the page warns you; the
Pull Request is still based on the scanned commit and GitHub shows any
conflicts. If your fork does not have the scanned commit, sync the fork on
GitHub (or scan the fork's URL) first.

### API

| Endpoint | What it does |
|----------|--------------|
| `POST /api/scan/github` | Scan a repository: `{"url": "..."}` |
| `POST /api/fix` | Start Fix All: `{"files": [{"path", "content"}], "label", "repository"}`; returns a job |
| `GET /api/jobs/{id}` | Live progress and result of a fix or publish job |
| `GET /api/fix/{id}/download` | The fixed files as a zip |
| `POST /api/pr/prepare` | Check access and get suggested texts: `{"fix_job_id", "token", "fork_url"}`; writes nothing |
| `POST /api/pr/publish` | Commit, push and open the Pull Request; requires `"approved": true` |
| `POST /api/agent/analyze` | Every finding explained (no LLM): evidence, why, what to fix, production impact, reliability |
| `GET /api/agent/overview` | Scope, what is sent to the LLM, approval rules, reliability figures and their methods |
| `GET /api/agent/fix/{id}/report` | A finished fix (cloud cost or GitHub Actions) as Finding → SOT → What to Fix → Results |
| `POST /api/agent/guardrails/analyze` | Every GitHub Actions finding explained in the same flow |
| `GET/POST/PATCH/DELETE /api/history` | History: every scan, its fixes and its pull request |
| `GET /api/agent/audit` | The audit trail (filter by `analysis`, `file`, `rule_id`, `event`, `fix_job`) |
| `POST /api/chat` | The agent in the chat (`messages`, `files`, `ratings`, optional `fix_job_id`) |

## AI agent

Static rules decide what is a finding; the agent explains each finding and
proposes a fix, the same way on the website, in the chat, in the CLI and over
MCP. Every finding, cloud cost or GitHub Actions, follows
**Finding → SOT → What to Fix → Results**, each step short and with its basis:

- **Finding**: what the agent shows (rule, file, line, the code around it) and
  its basis: a static rule matched it, not AI (marked when it is test code).
- **SOT** (source of truth): why it matters in one or two sentences, and the
  rule and documentation it is based on (`smells/catalog.yaml`, GitHub docs).
- **What to Fix**: what the agent will change and how (AI for code, exact
  rule-based edits for workflows, or "manual" when it needs your decision),
  the change itself once fixed, what to expect in production (improvements and
  risks, `smells/catalog.yaml`, `smells/guardrails_impact.yaml`) and the basis.
  No dollar figures.
- **Results**: model accuracy for the scan and the fix as one-line
  calculations (for example `72 ÷ 113 = 63.7%`), this run's result after a fix,
  and the metrics each number is calculated on (`oracle/agent/accuracy.py`).
  Scan accuracy and fix accuracy are never combined; when nothing was measured
  it says "not measured". Scan accuracy of workflow rules comes from a labelled
  set of example workflows (`bench/workflow_corpus`, `python -m
  bench.workflow_accuracy`), not yet from real repositories. The user's thumbs
  up/down is shown as "your review", not as accuracy. Fixes are checked by
  syntax and re-scan; tests and emulator API counts run only on your machine
  (CLI, MCP) when `.cloudcostguard.yml` sets `verify.test_command`; code from
  the website or a GitHub link is never run on the server.

```yaml
# .cloudcostguard.yml
verify:
  test_command: pytest -q tests   # run before and after a fix; pytest runs also count boto3 calls
  timeout: 600
  emulator: none                  # or moto: start a moto server for the tests
```

Approval: the agent only proposes. Starting a fix (which calls the LLM) needs
a confirmation; committing and opening a pull request needs **Proceed for PR** with a
confirmation, then **Raise PR** with a second confirmation; nothing is merged or deployed. The CLI writes a patch file and
changes files only with `--apply` after a second yes.

Security: secrets in code or chat messages (keys, tokens, connection strings,
private keys) are replaced by placeholders before anything is sent to the LLM
and restored in the answer. The chat sends findings and, on request, a few
lines of code, never whole files. `cloudsmell agent overview` lists exactly
what is sent.

Audit trail: every recommendation, proposed fix, verification, approval and
chat answer is appended to `.ccg-data/audit.jsonl` (website) or
`<folder>/.cloudcostguard/audit.jsonl` (CLI, MCP) with file, line, rule,
model, prompt version, analyzer and knowledge versions, time, diff and
verification (also readable at `GET /api/agent/audit`).

| Surface | How |
|---------|-----|
| Website | One workflow: Scan → Fix → Pull request. Every finding (cloud cost and GitHub Actions) opens the AI Agent with Finding → SOT → What to Fix → Results; the Fix buttons and the commit-gate banner are at the bottom. The Fix page shows the results (accuracy of this fix, how it was done, commit ready), then Proceed for PR → details → Raise PR → confirm → the PR link and description. History keeps every scan, fix and pull request |
| Chat | Explains findings, gives reliability with the method, scans a GitHub link, proposes a fix (Confirm button), reports the fix's diff and verification, rates and waives findings |
| CLI | `cloudsmell agent explain <folder>`, `cloudsmell agent fix <folder> [--apply]`, `cloudsmell agent overview` |
| MCP | `cloudsmell_analyze`, `cloudsmell_verify_fix` (checks a proposed change, never writes), `cloudsmell_overview`, `cloudsmell_explain` |

Code: `oracle/agent/` (`knowledge.py` cards, `reliability.py` figures,
`redact.py`, `audit.py`, `verify.py`, `core.py`, `cli.py`), `oracle/assistant.py`
(chat), `api/agent_routes.py`.

## Run a benchmark task (one command)

```bash
.venv/bin/ccg-bench run --task 001 --solution bench/tasks/task001/golden
```

This starts an emulator, runs task 001's tests against the solution, counts
the cloud API calls the solution makes, scans it with `cloudsmell`, and prints
a JSON report. To test your own code, point `--solution` at a directory that
contains a `handler.py` written to the task's `prompt.md`.

Options:

| Option | Meaning |
|--------|---------|
| `--emulator auto\|localstack\|moto` | `auto` (default) uses LocalStack if the Docker daemon is running and `LOCALSTACK_AUTH_TOKEN` is set, otherwise moto |
| `--endpoint URL` | use an emulator that is already running |
| `--repeat N` | run N times and report whether the call count is stable |
| `--out FILE` | write the report to a file |

Report shape:

```json
{
  "task": "001",
  "title": "Load a batch of orders from DynamoDB",
  "solution": ".../bench/tasks/task001/golden",
  "emulator": "moto",
  "tests": {"pass": true, "passed": 4, "failed": 0, "errors": 0},
  "api_calls": {"total": 5, "by_operation": {"dynamodb.BatchGetItem": 5}},
  "smells": {"total": 0, "by_rule": {}, "findings": []},
  "timing": {"test_seconds": [1.22], "total_seconds": 1.22}
}
```

Exit code is 0 when the tests pass, 1 otherwise.

### Oracle

```bash
.venv/bin/ccg-bench oracle --task 001 --before tests/fixtures/naive/task001 --after bench/tasks/task001/golden
```

Runs the task's tests on both versions and accepts the change only if
`after.tests_pass AND after.call_count < before.call_count`. Exit code 0 when
accepted. In Python: `oracle.evaluate(task_dir, code_before, code_after, emulator)`.

### Tasks

| Task | What it asks for | Targets | Golden calls | Naive calls |
|------|------------------|---------|-------------:|------------:|
| 001 | Load a batch of orders from DynamoDB | CS-001, CS-004 | 5 | 258 |
| 002 | List all archived order files in S3 | CS-003, CS-004 | 4 | 3 (fails tests) |
| 003 | Forward orders to an SQS queue | CS-001, CS-004 | 14 | 128 |
| 004 | Save a batch of orders to DynamoDB | CS-001, CS-004 | 7 | 124 |
| 005 | Get all orders of a customer from DynamoDB | CS-003, CS-004 | 4 | 3 (fails tests) |
| 006 | Delete a closed customer's files from S3 | CS-001, CS-003, CS-004 | 7 | 1,157 |
| 007 | Publish order status notifications to SNS | CS-001, CS-004 | 6 | 48 |
| 008 | Stream click events to Kinesis | CS-001, CS-004 | 6 | 753 |
| 009 | Load app configuration from SSM Parameter Store | CS-003, CS-004 | 7 | 4 (fails tests) |
| 010 | Load several secrets from Secrets Manager | CS-001, CS-004 | 5 | 52 |
| 011 | Delete cancelled orders from DynamoDB | CS-001, CS-004 | 7 | 124 |
| 012 | Find orders by status with a DynamoDB index | CS-003, CS-004 | 4 | 3 (fails tests) |
| 013 | Total size of a customer's files in S3 | CS-001, CS-003, CS-004 | 4 | 1,106 |
| 014 | Delete processed messages from an SQS queue | CS-001, CS-004 | 5 | 43 |
| 015 | List the email subscribers of an SNS topic | CS-003, CS-004 | 4 | 3 (fails tests) |
| 016 | Ship log lines to Kinesis Data Firehose | CS-001, CS-004 | 3 | 803 |
| 017 | Write audit events to CloudWatch Logs | CS-001, CS-004 | 6 | 608 |
| 018 | List the log streams of a CloudWatch Logs group | CS-003, CS-004 | 5 | 3 (fails tests) |
| 019 | Load named feature flags from SSM Parameter Store | CS-001, CS-004 | 4 | 30 |
| 020 | Find secrets by name prefix in Secrets Manager | CS-003, CS-004 | 4 | 3 (fails tests) |
| 021 | List the executions of a Step Functions state machine | CS-003, CS-004 | 4 | 3 (fails tests) |
| 022 | Move a customer's closed orders to an archive table | CS-001, CS-003, CS-004 | 30 | 367 (fails tests) |
| 023 | Look up the state of many EC2 instances | CS-001, CS-003, CS-004 | 3 | 153 |
| 024 | Daily totals of a CloudWatch metric for many stores | CS-001, CS-003, CS-004 | 2 | 153 |
| 025 | Delete retired parameters from SSM Parameter Store | CS-001, CS-004 | 5 | 34 |

Each task folder has `prompt.md`, `starter/`, `tests/`, `emulator/`
(LocalStack docker-compose), `metadata.yaml` (pinned SDK and emulator
versions) and `golden/`. The naive solutions in `tests/fixtures/naive/` are
used to test the call counter and the oracle.

Where moto is more lenient than AWS, the task's `tests/conftest.py` enforces
the real behaviour so a solution that would fail on AWS also fails here:
task 001 returns BatchGetItem results out of order, task 006 rejects
DeleteObjects with more than 1,000 keys, task 008 rejects one record of every
multi-record PutRecords request (as a throttled shard does), task 010
rejects BatchGetSecretValue with more than 20 IDs, task 014 rejects
DeleteMessageBatch with more than 10 entries, task 016 rejects PutRecordBatch
with more than 500 records, task 017 rejects unsorted or oversized
PutLogEvents batches, and task 024 rejects GetMetricData with more than 500
queries. Full list: [docs/emulator-gaps.md](docs/emulator-gaps.md).

### How API calls are counted

The task tests run in a pytest subprocess with the `oracle.callcount` plugin.
It wraps botocore's `BaseClient._make_api_call`, which every boto3 client and
resource call goes through, and counts a call only when the solution's code is
on the call stack. Calls made by the tests themselves (creating tables,
seeding data, checking results) are not counted. Retries happen below this
point, so each logical call counts once and the number is the same on every
run.

### Emulators

`emulator/docker-compose.yml` in each task starts LocalStack
(`localstack/localstack:2026.10.7`). Newer LocalStack images need a free auth
token (create one at https://app.localstack.cloud): export
`LOCALSTACK_AUTH_TOKEN` before running, or put it in `.env` for `ccg-web`.
Without Docker or the token, the runner uses a local moto server, which speaks the same AWS API, so tasks,
tests and counts are the same.

## False-positive rate (Phase 0 metric)

```bash
.venv/bin/python -m bench.false_positives            # JSON report, exit 1 if above 20%
```

Scans a labelled corpus (`examples/`, `tests/fixtures/naive/`, every task's
`golden/`). Real smells are marked in the code with `# smell: CS-xxx`; any
other finding counts as a false positive. Current result: 96 findings (Python, TypeScript, Java and C#), 0 false
positives, 0 missed. Pass your own folders to measure an agreed sample set.

That corpus was written for the detectors, so it is a regression check, not a
real-world number. On real code, see the next section.

### Real repositories

```bash
.venv/bin/python3.14 -m bench.real_repos scan     # 9 public repos, pinned commits
.venv/bin/python3.14 -m bench.real_repos report   # -> docs/real-repo-results.md
```

Nine public GitHub repositories (eShopOnWeb, AWS and Azure SDK samples,
Powertools for AWS Lambda, aws-sdk-pandas; Python, TypeScript, Java, C#) were
scanned and every finding was judged by hand as a real smell or a false alarm.
Result: **61.1% precision (110 of 180)**: 72-81% on SDK sample code, but low on
production libraries, where most findings were in test code against throwaway
tables, retry/polling loops, or calls with no batch API. Per-repo, per-rule and
per-language numbers and every false alarm with its reason:
[docs/real-repo-results.md](docs/real-repo-results.md).

Emulator vs real AWS differences are listed in
[docs/emulator-gaps.md](docs/emulator-gaps.md).

## Fixer (LLM, verified by the oracle)

```bash
export ANTHROPIC_API_KEY=...  # or the key named by llm.api_key_env
.venv/bin/ccg-bench fix --task 001 --solution path/to/code [--apply] [--out fix.json]
```

For each function with a CS-001 finding, the LLM gets the smell description,
fix hint and that function's code (plus the module's imports, for context)
and returns a rewritten function. The patch is applied to a temporary copy
and run through the oracle. If it is rejected, the LLM is asked again with
the reason (and the failing test output), up to `llm.max_attempts` times
(default 3). The report keeps every attempt plus the before/after API call
counts and the diff as evidence. `--apply` writes the fix to `handler.py`
only when it was accepted. v1 fixes CS-001 only.

### Teaching the LLM and measuring its accuracy

The fixer is taught inside each request (no fine-tuning): instructions, the
fix pattern per rule with the service's limits, and **worked examples**: one
realistic before/after fix per rule and language
([oracle/fix_examples.py](oracle/fix_examples.py), 12 examples). Fix All sends
only the CS-001 example for the file's language: measured, that is where
examples make fixes more correct (tests pass 84-88% → 92-96%, fewer broken
fixes) for about 27% more tokens; CS-003/CS-004 were already fixed 100%. `tests/test_fix_examples.py` checks every example
is itself correct (the scanner finds the smell, the answer applies, the result
parses and the smell is gone).

```bash
.venv/bin/python3.14 -m bench.llm_accuracy run --condition zero-shot   # without examples
.venv/bin/python3.14 -m bench.llm_accuracy run --condition few-shot    # with examples
.venv/bin/python3.14 -m bench.llm_accuracy report                      # -> docs/llm-accuracy.md
```

The test set is 35 files with 80 smells (25 benchmark tasks with their own
tests, plus the sample bad apps in four languages). It reports issues fixed,
tasks whose tests still pass after the fix, API calls before/after and tokens
used. Results: [docs/llm-accuracy.md](docs/llm-accuracy.md).

### LLM settings

The LLM is set in `.cloudcostguard.yml` (`llm.provider`: `anthropic`,
`openrouter` or `openai`; `llm.model`; `llm.api_key_env`; optional
`llm.base_url`; `llm.max_attempts`). It is used by Fix All, `ccg-bench fix`
and `ccg-bench run --model`. Current setting:

```yaml
llm:
  provider: anthropic
  model: claude-opus-5-5
  api_key_env: ANTHROPIC_API_KEY
```

Put the key in `.env` (`ANTHROPIC_API_KEY=sk-ant-...`, one `=`, no quotes);
it is read from the environment, never from the config file, and `.env` is
git-ignored. Restart `ccg-web` after changing it. For OpenRouter instead, set
`provider: openrouter`, an OpenRouter model ID such as
`anthropic/claude-opus-5.5`, and `api_key_env: OPENROUTER_API_KEY`.

## Model runs and leaderboard (step 0.5)

```bash
.venv/bin/ccg-bench run --task 001 --model anthropic/claude-opus-5.5 --out reports/opus-001.json
.venv/bin/ccg-bench leaderboard reports/*.json --out leaderboard.json
```

`--model` asks the LLM to write `handler.py` from the task's `prompt.md` and
starter code (saved under `bench/runs/<model>/`), then runs it like any other
solution. The leaderboard lists, per model: tasks run, % passing tests,
average smells and average API calls.

## Guardrails

- **Pre-commit hook** (`hooks/pre-commit`): scans the staged version of
  changed files and blocks the commit on any error-severity smell, unless a
  waiver documents it. Install: copy it to `.git/hooks/pre-commit`. Run
  `hooks/demo.sh` to see it block a known-bad snippet in a throwaway repo.
- **MCP server** (`cloudsmell-mcp`): tools `cloudsmell_scan` and
  `cloudsmell_explain` for Cursor and other MCP clients. Setup:
  [mcp-server/README.md](mcp-server/README.md).
- **CI** (`ci/github/cloudsmell.yml`): GitHub Actions template that scans on
  every pull request, posts one summary comment (updated on later pushes) and
  fails on error-severity smells.
- **Benchmark in CI** (`.github/workflows/benchmark.yml`, Phase 1 step 1.1):
  runs on every pull request and push to `main` in this repository. Each
  task's golden solution goes through `ccg-bench run --repeat 3` on moto; the
  job fails if a task's tests fail, its call count changes between runs, or
  the analyzer finds a smell in it. The run page shows a summary table
  (`python -m bench.ci_summary`) and the JSON reports are kept as an artifact.
- **GitHub Actions security** (18 rules, GHA-001..018): unpinned actions,
  token permissions, script injection, hard-coded secrets, `curl | bash`,
  unpinned images, self-hosted runners on pull requests, "pwn request"
  checkouts, deprecated actions, Dependabot and CODEOWNERS, and more. Each rule
  cites the official GitHub documentation; full guide with bad/good examples:
  [docs/guardrails.md](docs/guardrails.md). Check any repository:
  `cloudsmell guardrails https://github.com/owner/repo` (or a local folder), or
  paste the link on the web UI's Guardrails page. Our own workflows must pass
  (`tests/test_workflow_security.py`).
- **Fix workflows**: most guardrail findings are fixed automatically with exact
  edits (no AI): actions pinned to commit SHAs, deprecated versions upgraded,
  token permissions, job timeouts (30 minutes by default), `${{ }}` moved out
  of scripts into `env:`, `persist-credentials: false`, Dependabot for actions,
  and CODEOWNERS when you name the owner. Every change is re-checked against
  all rules. In the web UI click **Fix workflows** on the Scan or Guardrails
  page, review the diff on the Fix page, then **Commit & Raise PR** (same flow
  as Fix All). From the terminal: `cloudsmell guardrails <folder> --fix`. On 7
  public repositories it fixed 405 of 457 findings (errors 109 → 11).
- **Config** (`.cloudcostguard.yml`): enabled rules, emulator, LLM settings
  and waiver files. Waivers live in `cloudcostguard-waivers.yml` and each one
  needs a reason.

## Web UI

A browser UI over the same engine. Nothing in it
reimplements analysis, benchmark or oracle logic; it calls the existing
modules.

| Page | What you can do |
|------|-----------------|
| Scan | Scan samples, uploaded files, pasted code or a GitHub repository; every finding with the AI Agent (Finding → SOT → What to Fix → Results); Fix with AI Agent / Fix workflows at the bottom, then Fix (results) and Pull request as the next steps |
| History | Every scan, the fixes made from it and the pull request; open any of them again |
| Rules | Two tabs: cloud cost rules (catalog, examples, fix hints) and GitHub Actions guardrails (rule cards grouped by what they protect, each with a risky and a safe example; then config, waivers, pre-commit, MCP, CI, check a repository) |

```bash
# one-time
.venv/bin/pip install -e ".[api]"
(cd web && npm install && npm run build)

# run: API + built UI on http://127.0.0.1:8787  (CCG_PORT to change)
.venv/bin/ccg-web
```

For UI development, run `ccg-web` and `cd web && npm run dev` (Vite on
http://localhost:5173 with hot reload; `/api` is proxied to port 8787).

Notes:

- Benchmark runs, the oracle, the fixers, publishing and model runs are
  background jobs, run one at a time; the UI shows live progress. Jobs live in
  memory, except finished Fix All results (`.ccg-data/fix-results/`).
- Running a benchmark executes the solution's code on this machine (against
  the emulator, never real AWS). The server binds to 127.0.0.1 for that reason.
- Solutions are always copied to a temporary directory; repository files are
  never modified. The fixer offers the fixed `handler.py` as a download.
- `ccg-web` reads `.env` at startup (`ANTHROPIC_API_KEY`, optional
  `GITHUB_TOKEN`, `LOCALSTACK_AUTH_TOKEN`); keys are never returned by the API. Model-run reports are saved in `.ccg-data/` so
  the leaderboard survives restarts; export it as `leaderboard.json`.
- Emulator: Auto uses LocalStack when the Docker daemon is running and
  `LOCALSTACK_AUTH_TOKEN` is set, else moto.

| Part | Stack |
|------|-------|
| `api/` | FastAPI (`app.py`: scan, GitHub scan, rules; `fix_routes.py`: Fix All; `pr_routes.py`: commit, push, Pull Request; `bench_routes.py`: tasks, runs, oracle, benchmark fixer, model runs, leaderboard; `guard_routes.py`: guardrails) |
| `web/` | React 19, TypeScript, Vite, Tailwind CSS, TanStack Query, React Router, Shiki |

## Rules (v0.1)

| ID | Name | Severity | Python | TypeScript | Java | C# |
|----|------|----------|--------|------------|------|----|
| CS-001 | N+1 cloud calls | error | yes | yes | yes | yes |
| CS-002 | Full scan | — | planned | planned | planned | planned |
| CS-003 | Missing pagination | warning | yes | yes | yes (AWS) | yes |
| CS-004 | Client per call | error | yes | yes | yes | yes |
| CS-005 | Billed sleep / poll | — | planned | planned | planned | planned |
| CS-006 | Chained calls | — | planned | planned | planned | planned |

### Languages and SDKs

| Language | Files | SDKs checked |
|----------|-------|--------------|
| Python | `.py` | AWS: `boto3` clients, resources and sessions |
| TypeScript | `.ts`, `.tsx`, `.mts`, `.cts` | AWS SDK for JavaScript v3 (`@aws-sdk/*`, `lib-dynamodb`); Azure: Blob, Queue and Table storage, Cosmos DB, Service Bus, Event Hubs, Key Vault |
| Java | `.java` | AWS SDK for Java v2 (`software.amazon.awssdk.*`); Azure (`com.azure.*`): Blob, Queue and Table storage, Cosmos DB, Service Bus, Event Hubs, Key Vault |
| C# | `.cs` | AWS SDK for .NET (`Amazon.*`: `AmazonXClient`, `IAmazonX`); Azure: Cosmos DB (`Microsoft.Azure.Cosmos`), Blob, Queue and Table storage, Service Bus, Event Hubs, Key Vault |

One scan handles all four languages together. Plain JavaScript (`.js`) is not
scanned. Fix All (Phase 2) works for the same four languages.

Rule details, examples and limitations are in [smells/catalog.yaml](smells/catalog.yaml).
Overlap with existing public detectors is listed in
[docs/detector-mapping.md](docs/detector-mapping.md).

## CLI

```
cloudsmell scan <path> [<path> ...] [--format json|text|markdown] [--config FILE]
cloudsmell scan --staged [--format ...]      # staged changes (used by the pre-commit hook)
```

Output (JSON, the default):

```json
{
  "findings": [
    {
      "rule_id": "CS-001",
      "file": "examples/bad_app/handler.py",
      "line": 15,
      "message": "S3 put_object called inside for-loop",
      "severity": "error"
    }
  ]
}
```

Exit codes: `0` no error-severity findings (warnings allowed), `1` at least one
error finding, `2` usage error. Files that cannot be parsed are skipped with a
warning on stderr.

### Scan a GitHub repository by URL

Added at the project owner's request (not part of the implementation guide).

```bash
cloudsmell scan https://github.com/owner/repo                          # default branch
cloudsmell scan https://github.com/owner/repo/tree/develop/services    # one branch, one folder
cloudsmell scan ./src https://github.com/owner/other-repo              # mix local paths and URLs
```

The repository is downloaded as a gzip archive (GitHub's "Download" link, which
does not count against the API rate limit) and read as a stream: only Python
and TypeScript files are kept, in memory, so nothing is extracted to disk and
git is not needed. Dependency and build folders (`node_modules`, `.venv`,
`dist`, ...) are skipped, as for local scans. Findings are reported as
`owner/repo/<path>`. Limits: 200 MB archive, 5,000 source files, 1 MB per file.

Private repositories: set `GITHUB_TOKEN` (in the shell, or in `.env` for
`ccg-web`) to a token with read access; the GitHub REST API is then used.

The web UI has the same option (Scan → GitHub); the API is
`POST /api/scan/github` with `{"url": "..."}`.

## Repository layout

```
CloudSmell/
├── README.md                         # main documentation (this file)
├── SETUP.md                          # beginner step-by-step setup guide (Windows & Mac)
├── Documentation.md                  # plain-language overview, uses & benefits
├── CloudSmell-Walkthrough.pptx       # walkthrough presentation deck
├── Demo_Video.mp4                    # demo walkthrough video
├── clouds.py                         # standalone Cloud Tests demo script
├── pyproject.toml                    # Python project definition & dependencies
├── docs/                             # implementation guide, detector mapping, reports
├── smells/                           # rule IDs, remediation & guardrails impact catalogs
├── cloudsmell_polyglot/              # analyzer: engine, CLI, GitHub download, plugins
│   ├── plugins/python/               # boto3 rules (CS-001, CS-003, CS-004)
│   ├── plugins/typescript/           # AWS SDK v3 + Azure SDK rules (tree-sitter)
│   ├── plugins/java/                 # AWS SDK v2 + Azure SDK rules (tree-sitter)
│   └── plugins/csharp/               # AWS SDK for .NET + Azure SDK rules (tree-sitter)
├── examples/                         # known-bad / known-good sample apps
├── bench/
│   ├── tasks/                        # task001 … task025 (Phase 1: 25 tasks)
│   ├── workflow_corpus/              # labelled GitHub Actions workflows
│   └── runner/                       # ccg-bench CLI
├── oracle/                           # emulator, API call counter, oracle, fixer, agent, PR
├── mcp-server/                       # MCP server (cloudsmell_scan, cloudsmell_explain)
├── hooks/                            # pre-commit hook and demo
├── api/                              # web API (FastAPI) for the UI
├── web/                              # web UI (React + Vite)
├── ci/github/                        # GitHub Actions template
└── tests/                            # analyzer, benchmark, oracle, fixers & guardrail tests
```

## How the Python detectors work

The analyzer parses each file with Python's `ast` module (no code is run) and
only looks at files that import `boto3`.

1. It records which names hold a boto3 client, resource or session
   (`s3 = boto3.client("s3")`, `self.table = dynamodb.Table(...)`, items of
   `bucket.objects.all()`), per function scope.
2. It walks the code keeping track of the enclosing function and loops, and
   checks every SDK call:
   - **CS-001:** an API call inside a for/while loop or comprehension that runs
     once per item. Batch operations, one call per page of a pagination loop,
     and `batch_writer` calls are not flagged.
   - **CS-003:** a paginated operation (`list_objects_v2`, `scan`, `query`,
     `list_*`, ...) in a function that never passes or reads a continuation
     token. Calls with an explicit page size (`Limit`, `MaxKeys`, ...) are
     not flagged.
   - **CS-004:** `boto3.client/resource` (or `Session().client/resource`)
     inside a loop or a Lambda handler (`lambda_handler`, `handler`,
     `*_handler`, or a function taking `(event, context)`).

Known limitations are listed per rule in the catalog. The main one is that
detection works within a single function: a call made in a helper that is
called from a loop is not flagged.

## How the TypeScript detectors work (Phase 1)

`.ts`, `.tsx`, `.mts` and `.cts` files are parsed with tree-sitter (installed
with pip; no Node.js needed). Only files that import `@aws-sdk/*` or a
supported `@azure/*` package are analysed. One `cloudsmell scan` run handles
a mixed Python + TypeScript repository.

- **AWS SDK for JavaScript v3:** `new XClient()`, `client.send(new XCommand())`
  (also when the command is in a variable), aggregated clients
  (`s3.getObject()`), `@aws-sdk/lib-dynamodb` document clients, and
  `paginateX()` paginators. Batch and paginated operations use the same lists
  as the Python plugin.
- **Azure SDK:** Blob, Queue and Table storage, Cosmos DB, Service Bus, Event
  Hubs and Key Vault clients (`new XClient()`, `fromConnectionString()`), their
  sub-clients (`getContainerClient()`, `database().container()`, ...), and
  paged results (`fetchNext()`, `byPage()`).
- **Loops:** `for`, `for...of`, `for await`, `for...in`, `while`, `do...while`,
  and array callbacks (`ids.map(...)`, `forEach`, ...), which run once per
  element, as in `Promise.all(ids.map(id => client.send(...)))`.
- **Handlers (CS-004):** Lambda handlers (`handler`, `*Handler`, or
  `(event, context)` parameters) and Azure Functions handlers
  (`(request, context)` parameters).

Samples: `examples/ts_bad_app` (every smell marked `// smell: CS-xxx`) and
`examples/ts_good_app` (no findings).

## How the Java and C# detectors work

Both use tree-sitter (installed with pip) and only analyse files that import
an AWS or Azure SDK. Variables, fields, properties and constructor parameters
are tracked by their value **and by their declared type**, so a client that
is injected (`public Handler(DynamoDbClient ddb)`, `IAmazonS3 s3`) is found too.

- **Java, AWS SDK v2:** clients from `XClient.create()` or
  `XClient.builder()...build()`; calls such as `ddb.getItem(...)`;
  `listObjectsV2Paginator(...)` and continuation tokens (`exclusiveStartKey`,
  `continuationToken`, ...) count as pagination; `maxKeys` / `limit` as an
  intentional page size.
- **Java, Azure:** clients from `new XClientBuilder()...buildClient()`;
  sub-clients from `getBlobContainerClient(...)`, `getDatabase(...)`,
  `getContainer(...)`; local getters (`getBlobUrl()`, ...) are not API calls.
- **C#, AWS SDK for .NET:** clients from `new AmazonXClient()` (or typed as
  `IAmazonX`); calls such as `GetItemAsync(...)` (the `Async` suffix is
  ignored when matching operations); `client.Paginators.X(...)` counts as
  pagination.
- **C#, Azure:** `new CosmosClient(...)` and the other Azure clients;
  `GetContainer(...)`; `GetItemQueryIterator(...).ReadNextAsync()` read once
  without `HasMoreResults` is CS-003. Cosmos DB code that sets
  `AllowBulkExecution` is not flagged for per-item calls, because the SDK then
  groups concurrent point operations into bulk requests.
- **Loops:** `for`, for-each / `foreach` (also `await foreach`), `while`,
  `do`, and lambdas passed to Java streams (`forEach`, `map`, ...) or C# LINQ
  and `Parallel.ForEach` (`ids.Select(id => ...)`).
- **Handlers (CS-004):** Java `handleRequest`, methods taking a Lambda
  `Context` or annotated `@FunctionName`; C# `FunctionHandler`, methods taking
  `ILambdaContext` / `FunctionContext`, or with `[Function]` / `[FunctionName]`.
  Clients created in constructors are not flagged.
- Build output folders (`target/`, `obj/`, `.gradle/`) are skipped.

Known limitations: Azure CS-003 in Java is not detected (Azure Java list
results page automatically when iterated); the DynamoDB enhanced client
(Java) and `DynamoDBContext` (.NET) are not analysed.

Samples: `examples/java_bad_app`, `examples/java_good_app`,
`examples/cs_bad_app`, `examples/cs_good_app`.
