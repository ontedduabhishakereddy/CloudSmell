# Guardrails: GitHub Actions security rules

CloudSmell checks GitHub Actions workflows against **18 security rules**. Every rule is based on official GitHub documentation (linked under each rule) or on the OpenSSF Scorecard checks published on GitHub.

The rules live in `cloudsmell_polyglot/workflow_audit.py`; this page explains each one. A test (`tests/test_workflow_security.py`) fails if a rule is missing from this page or its links change.

## How to run the check

| Where | How |
|-------|-----|
| Any GitHub repository | `cloudsmell guardrails https://github.com/<owner>/<repo>` (set `GITHUB_TOKEN` for private repositories) |
| A local checkout | `cloudsmell guardrails path/to/repo` |
| Web UI | **Guardrails** page → *Check a GitHub repository*: paste the link |
| This repository | `pytest tests/test_workflow_security.py` (our own workflows and the CI template must pass every workflow rule) |

Only the workflow files (`.github/workflows/*.yml`), `dependabot.yml`, Renovate config and `CODEOWNERS` are downloaded. The command exits with code 1 when an **error** rule fails, so it can gate CI. **Warnings** are reported but do not fail.

## Fixing the findings automatically

Most findings can be fixed without a human decision. The fixer makes exact text edits (no AI), so comments and formatting stay as they were, and it never commits by itself:

| Where | How |
|-------|-----|
| Web UI | **Scan** a GitHub repository (or **Guardrails** → *Check a GitHub repository*) → **Fix workflows**. The Fix page shows progress, every change as a diff, and **Commit & Raise PR**, exactly like Fix All for code. |
| A local checkout | `cloudsmell guardrails path/to/repo --fix [--timeout-minutes 30] [--codeowners @org/team]` (edits the files in place) |
| Any GitHub repository | `cloudsmell guardrails https://github.com/<owner>/<repo> --fix` prints the changes as a diff |
| API | `POST /api/guardrails/fix` with `{"files": {...}, "repository": {...}}`: a background job with the same result as Fix All |

A change is kept only if the file is still valid YAML, the finding is gone and no new finding appears (the file is audited again after each rule's edits). Tags are resolved to commit SHAs through git's public endpoint, which has no API rate limit; `GITHUB_TOKEN` is used for private actions.

Token permissions (GHA-002): the workflow gets `contents: read`, and each job that needs more gets its own `permissions:` block. The scopes are read from what the job runs (git push, releases, `gh pr`, code scanning, Pages, cloud login) and from a list of known actions with the scopes their documentation asks for (`KNOWN_TOKEN_ACTIONS` in `cloudsmell_polyglot/workflow_fix.py`). If a job hands the token to an action that is not in the list, or to a script, its needs cannot be known and the workflow is left as it is.

On the 7 public repositories with workflows from the results below (checked 2026-12-06, no code owner given), it fixed **410 of 457 findings (90%)** and errors went from 109 to 6. All 80 rewritten shell scripts pass `bash -n`.

| Rule | Fixed automatically | What it does / why not |
|------|---------------------|------------------------|
| GHA-001 | yes (86 of 86) | Pins the action or reusable workflow to the full commit SHA of its tag, keeping the version in a comment (`@<sha> # v4.2.2`). |
| GHA-002 | yes (17 of 17) | Adds top-level `permissions: contents: read`, and gives each job that writes (git push, releases, pull requests, issues, code scanning, Pages, cloud login) its own `permissions:` with the scopes it needs. Actions that are handed the token are looked up in a list of known actions; the fix is skipped when a job's needs cannot be known (an unlisted action or script gets the token, github-script, gh api, remote reusable workflows). |
| GHA-003 | no | Changing the trigger changes when the workflow runs and what it can do; review it by hand (see GHA-014). |
| GHA-004 | yes (80 of 82) | Moves each `${{ }}` expression into the step's `env:` and uses the variable in the script, keeping the shell's quoting. Skipped for quoted heredocs, quoted YAML scripts and other shells. |
| GHA-005 | yes (80 of 84) | Adds `persist-credentials: false` to actions/checkout. Skipped when the job pushes with git. |
| GHA-006 | yes (133 of 133) | Adds `timeout-minutes` (30 by default, can be changed) to every job that has none. |
| GHA-007 | no | Revoke the secret, store it in the repository's encrypted secrets and use ${{ secrets.NAME }}; only the owner can do this. |
| GHA-008 | no | Download a fixed version and verify its checksum instead of piping a script into the shell; do this by hand. |
| GHA-009 | no | Look up the image's digest in its registry and pin it as image@sha256:… |
| GHA-010 | no | Moving to GitHub-hosted runners or restricting the trigger is an infrastructure decision. |
| GHA-011 | no | Check by hand that the workflow does not trust data from the triggering run or comment. |
| GHA-012 | yes (none found here) | Removes ACTIONS_ALLOW_UNSECURE_COMMANDS. |
| GHA-013 | no | Replace `secrets: inherit` with only the secrets the called workflow uses. |
| GHA-014 | no | Running pull request code with secrets must be redesigned by hand (split it into an unprivileged workflow). |
| GHA-015 | yes (10 of 10) | Upgrades the deprecated official action to its latest release and pins it; inputs the new version no longer accepts are flagged for review. |
| GHA-016 | no | Move `id-token: write` to the permissions of the jobs that log in to the cloud. |
| GHA-017 | yes (4 of 4) | Adds a `github-actions` entry to .github/dependabot.yml (creating the file if needed). |
| GHA-018 | yes (when a code owner is given; 5 found, none given in this run) | Adds `/.github/workflows/ <owners>` to CODEOWNERS when the code owner is given. |

## Summary

| Rule | Title | Level | Checks |
|------|-------|-------|--------|
| [GHA-001](#gha-001) | Action not pinned to a full commit SHA | error | each workflow file |
| [GHA-002](#gha-002) | Missing or overly broad token permissions | error | each workflow file |
| [GHA-003](#gha-003) | pull_request_target trigger | error | each workflow file |
| [GHA-004](#gha-004) | Expression inside a run: script (injection risk) | error | each workflow file |
| [GHA-005](#gha-005) | Checkout keeps the token on disk | warning | each workflow file |
| [GHA-006](#gha-006) | Job has no timeout | warning | each workflow file |
| [GHA-007](#gha-007) | Hard-coded secret or token | error | each workflow file |
| [GHA-008](#gha-008) | Remote script piped into a shell | warning | each workflow file |
| [GHA-009](#gha-009) | Container image not pinned to a digest | warning | each workflow file |
| [GHA-010](#gha-010) | Self-hosted runner reachable from pull requests | warning | each workflow file |
| [GHA-011](#gha-011) | Privileged trigger (workflow_run / issue_comment) | warning | each workflow file |
| [GHA-012](#gha-012) | Insecure workflow commands re-enabled | error | each workflow file |
| [GHA-013](#gha-013) | All secrets passed to a reusable workflow | warning | each workflow file |
| [GHA-014](#gha-014) | Pull request code checked out in a privileged workflow | error | each workflow file |
| [GHA-015](#gha-015) | Deprecated action version | warning | each workflow file |
| [GHA-016](#gha-016) | OIDC token granted to the whole workflow | warning | each workflow file |
| [GHA-017](#gha-017) | Actions are not kept up to date | warning | the repository |
| [GHA-018](#gha-018) | Workflow changes are not reviewed by code owners | warning | the repository |

**7 errors** (fail the check) and **11 warnings**. Rules GHA-001 to GHA-016 check each workflow file; GHA-017 and GHA-018 check repository files and run only when the repository has workflows.

## Rules

### GHA-001

**Action not pinned to a full commit SHA** · level: `error` · checks: each workflow

**Why it matters.** A tag such as @v4 or a branch can be moved to different code at any time, so a compromised action would run in your workflow with your token and secrets.

**How to fix.** Pin every third-party action and reusable workflow to a full 40-character commit SHA, with the version in a comment (uses: owner/action@<sha> # v4.2.0). Let Dependabot update the SHAs. Exception: SLSA's generator workflows must be referenced by release tag, and are not reported.

**Automatic fix.** Pins the action or reusable workflow to the full commit SHA of its tag, keeping the version in a comment (`@<sha> # v4.2.2`).

Not compliant:

```yaml
- uses: actions/checkout@v4
```

Compliant:

```yaml
- uses: actions/checkout@11d5960a326750d5838078e36cf38b85af677262 # v4.4.0
```

References:

- https://docs.github.com/en/actions/reference/security/secure-use
- https://github.com/ossf/scorecard/blob/main/docs/checks.md

### GHA-002

**Missing or overly broad token permissions** · level: `error` · checks: each workflow

**Why it matters.** Without a permissions key the GITHUB_TOKEN gets the repository's default, which can include write access to code, packages and releases. write-all gives every scope.

**How to fix.** Set top-level `permissions: {}` or `contents: read`, and grant extra scopes only to the job that needs them.

**Automatic fix.** Adds top-level `permissions: contents: read`, and gives each job that writes (git push, releases, pull requests, issues, code scanning, Pages, cloud login) its own `permissions:` with the scopes it needs. Actions that are handed the token are looked up in a list of known actions; the fix is skipped when a job's needs cannot be known (an unlisted action or script gets the token, github-script, gh api, remote reusable workflows).

Not compliant:

```yaml
on: [push]
jobs: ...            # no permissions key
```

Compliant:

```yaml
on: [push]
permissions:
  contents: read
```

References:

- https://docs.github.com/en/actions/writing-workflows/choosing-what-your-workflow-does/controlling-permissions-for-github_token
- https://github.com/ossf/scorecard/blob/main/docs/checks.md

### GHA-003

**pull_request_target trigger** · level: `error` · checks: each workflow

**Why it matters.** pull_request_target runs in the context of the base repository, with secrets and a write token, for pull requests opened from forks.

**How to fix.** Use the pull_request trigger. If you really need pull_request_target, never check out or run the pull request's code in it (see GHA-014).

**Automatic fix.** No: Changing the trigger changes when the workflow runs and what it can do; review it by hand (see GHA-014).

Not compliant:

```yaml
on: pull_request_target
```

Compliant:

```yaml
on: pull_request
```

References:

- https://docs.github.com/en/actions/reference/workflows-and-actions/events-that-trigger-workflows
- https://securitylab.github.com/resources/github-actions-preventing-pwn-requests/

### GHA-004

**Expression inside a run: script (injection risk)** · level: `error` · checks: each workflow

**Why it matters.** ${{ }} expressions are pasted into the shell script before it runs, so a pull request title, branch name or comment can inject shell commands. Reported as an error when the expression is one of the values GitHub lists as attacker-controlled (titles, bodies, comments, commit messages, branch names); other expressions (matrix values, step outputs, inputs) are reported as a hardening warning.

**How to fix.** Pass the value through an environment variable (env: TITLE: ${{ github.event.pull_request.title }}) and use "$TITLE" in the script.

**Automatic fix.** Moves each `${{ }}` expression into the step's `env:` and uses the variable in the script, keeping the shell's quoting. Skipped for quoted heredocs, quoted YAML scripts and other shells.

Not compliant:

```yaml
- run: echo "${{ github.event.pull_request.title }}"
```

Compliant:

```yaml
- run: echo "$TITLE"
  env:
    TITLE: ${{ github.event.pull_request.title }}
```

References:

- https://docs.github.com/en/actions/concepts/security/script-injections
- https://docs.github.com/en/actions/reference/security/secure-use
- https://securitylab.github.com/resources/github-actions-untrusted-input/

### GHA-005

**Checkout keeps the token on disk** · level: `warning` · checks: each workflow

**Why it matters.** actions/checkout stores the GITHUB_TOKEN for later git commands by default; any later step, including third-party actions and build scripts, can read it.

**How to fix.** Set `persist-credentials: false` on actions/checkout unless a later step must push.

**Automatic fix.** Adds `persist-credentials: false` to actions/checkout. Skipped when the job pushes with git.

Not compliant:

```yaml
- uses: actions/checkout@<sha>
```

Compliant:

```yaml
- uses: actions/checkout@<sha>
  with:
    persist-credentials: false
```

References:

- https://github.com/actions/checkout

### GHA-006

**Job has no timeout** · level: `warning` · checks: each workflow

**Why it matters.** A hung job runs until GitHub's default limit, using paid runner minutes and blocking the queue.

**How to fix.** Set `timeout-minutes` on every job.

**Automatic fix.** Adds `timeout-minutes` (30 by default, can be changed) to every job that has none.

Not compliant:

```yaml
jobs:
  build:
    runs-on: ubuntu-latest
```

Compliant:

```yaml
jobs:
  build:
    runs-on: ubuntu-latest
    timeout-minutes: 15
```

References:

- https://docs.github.com/en/actions/reference/workflows-and-actions/workflow-syntax

### GHA-007

**Hard-coded secret or token** · level: `error` · checks: each workflow

**Why it matters.** Anything in a workflow file is readable by everyone who can read the repository, and stays in the git history even after it is deleted.

**How to fix.** Remove it, revoke the credential, and store it as an encrypted secret (${{ secrets.NAME }}).

**Automatic fix.** No: Revoke the secret, store it in the repository's encrypted secrets and use ${{ secrets.NAME }}; only the owner can do this.

Not compliant:

```yaml
env:
  AWS_ACCESS_KEY_ID: AKIAIOSFODNN7EXAMPLE
```

Compliant:

```yaml
env:
  AWS_ACCESS_KEY_ID: ${{ secrets.AWS_ACCESS_KEY_ID }}
```

References:

- https://docs.github.com/en/actions/reference/security/secure-use

### GHA-008

**Remote script piped into a shell** · level: `warning` · checks: each workflow

**Why it matters.** curl ... | bash runs whatever the server returns at that moment, without a pinned version or a checksum.

**How to fix.** Download the script or binary at a fixed version, verify its checksum, then run it; or use a pinned action.

**Automatic fix.** No: Download a fixed version and verify its checksum instead of piping a script into the shell; do this by hand.

Not compliant:

```yaml
- run: curl -sSL https://example.com/install.sh | bash
```

Compliant:

```yaml
- run: |
    curl -sSLo tool.tar.gz https://example.com/releases/v1.4.2/tool.tar.gz
    echo "<sha256>  tool.tar.gz" | sha256sum -c -
```

References:

- https://github.com/ossf/scorecard/blob/main/docs/checks.md
- https://docs.github.com/en/actions/reference/security/secure-use

### GHA-009

**Container image not pinned to a digest** · level: `warning` · checks: each workflow

**Why it matters.** An image tag such as node:20 or :latest can point to a different image tomorrow.

**How to fix.** Reference container, service and docker:// images by digest (image@sha256:...).

**Automatic fix.** No: Look up the image's digest in its registry and pin it as image@sha256:…

Not compliant:

```yaml
container: node:20
services:
  db:
    image: postgres:16
```

Compliant:

```yaml
container: node@sha256:<digest>
services:
  db:
    image: postgres@sha256:<digest>
```

References:

- https://github.com/ossf/scorecard/blob/main/docs/checks.md
- https://docs.github.com/en/actions/reference/workflows-and-actions/workflow-syntax

### GHA-010

**Self-hosted runner reachable from pull requests** · level: `warning` · checks: each workflow

**Why it matters.** Code from a pull request runs on your own machine, which may keep files, credentials or network access between jobs.

**How to fix.** Use GitHub-hosted runners for workflows that pull requests can trigger, or ephemeral, isolated self-hosted runners.

**Automatic fix.** No: Moving to GitHub-hosted runners or restricting the trigger is an infrastructure decision.

Not compliant:

```yaml
on: pull_request
jobs:
  test:
    runs-on: [self-hosted, linux]
```

Compliant:

```yaml
on: pull_request
jobs:
  test:
    runs-on: ubuntu-latest
```

References:

- https://docs.github.com/en/actions/reference/security/secure-use

### GHA-011

**Privileged trigger (workflow_run / issue_comment)** · level: `warning` · checks: each workflow

**Why it matters.** These triggers run with secrets and a write token on the default branch, but react to events that anyone can cause (a comment, a pull request's workflow finishing).

**How to fix.** Do not use data or artifacts from the triggering event without validating them, and check who triggered the run before doing anything privileged.

**Automatic fix.** No: Check by hand that the workflow does not trust data from the triggering run or comment.

Not compliant:

```yaml
on:
  issue_comment:
jobs:
  deploy: ...   # acts on any comment
```

Compliant:

```yaml
on:
  issue_comment:
jobs:
  deploy:
    if: github.event.comment.author_association == 'OWNER'
```

References:

- https://docs.github.com/en/actions/reference/workflows-and-actions/events-that-trigger-workflows
- https://securitylab.github.com/resources/github-actions-preventing-pwn-requests/

### GHA-012

**Insecure workflow commands re-enabled** · level: `error` · checks: each workflow

**Why it matters.** ACTIONS_ALLOW_UNSECURE_COMMANDS turns back on the set-env and add-path commands, which GitHub deprecated because any log output could change the environment of later steps.

**How to fix.** Remove the variable and write to $GITHUB_ENV / $GITHUB_PATH instead.

**Automatic fix.** Removes ACTIONS_ALLOW_UNSECURE_COMMANDS.

Not compliant:

```yaml
env:
  ACTIONS_ALLOW_UNSECURE_COMMANDS: true
```

Compliant:

```yaml
- run: echo "MY_VAR=value" >> "$GITHUB_ENV"
```

References:

- https://blog.github.com/changelog/2020-10-01-github-actions-deprecating-set-env-and-add-path-commands/
- https://docs.github.com/en/actions/reference/security/secure-use

### GHA-013

**All secrets passed to a reusable workflow** · level: `warning` · checks: each workflow

**Why it matters.** `secrets: inherit` hands every repository and organization secret to the called workflow, not just the ones it needs.

**How to fix.** Pass only the secrets the called workflow uses: secrets: { NAME: ${{ secrets.NAME }} }.

**Automatic fix.** No: Replace `secrets: inherit` with only the secrets the called workflow uses.

Not compliant:

```yaml
jobs:
  call:
    uses: org/repo/.github/workflows/deploy.yml@<sha>
    secrets: inherit
```

Compliant:

```yaml
jobs:
  call:
    uses: org/repo/.github/workflows/deploy.yml@<sha>
    secrets:
      DEPLOY_KEY: ${{ secrets.DEPLOY_KEY }}
```

References:

- https://docs.github.com/en/actions/how-tos/reuse-automations/reuse-workflows

### GHA-014

**Pull request code checked out in a privileged workflow** · level: `error` · checks: each workflow

**Why it matters.** Checking out the pull request's head in a pull_request_target or workflow_run workflow runs untrusted code with secrets and a write token (a "pwn request").

**How to fix.** Run untrusted code only under the pull_request trigger; pass results to a privileged workflow as data (artifacts), and treat them as untrusted.

**Automatic fix.** No: Running pull request code with secrets must be redesigned by hand (split it into an unprivileged workflow).

Not compliant:

```yaml
on: pull_request_target
...
- uses: actions/checkout@<sha>
  with:
    ref: ${{ github.event.pull_request.head.sha }}
```

Compliant:

```yaml
on: pull_request          # untrusted code runs without secrets
...
- uses: actions/checkout@<sha>
```

References:

- https://securitylab.github.com/resources/github-actions-preventing-pwn-requests/
- https://docs.github.com/en/actions/reference/workflows-and-actions/events-that-trigger-workflows

### GHA-015

**Deprecated action version** · level: `warning` · checks: each workflow

**Why it matters.** Old major versions of the official actions run on retired Node.js runtimes or were shut down, and no longer receive security fixes.

**How to fix.** Upgrade to the current major version (and pin it to its commit SHA).

**Automatic fix.** Upgrades the deprecated official action to its latest release and pins it; inputs the new version no longer accepts are flagged for review.

Not compliant:

```yaml
- uses: actions/upload-artifact@v3
```

Compliant:

```yaml
- uses: actions/upload-artifact@<sha> # v4
```

References:

- https://blog.github.com/changelog/2023-09-22-github-actions-transitioning-from-node-16-to-node-20/
- https://blog.github.com/changelog/2024-04-16-deprecation-notice-v3-of-the-artifact-actions/

### GHA-016

**OIDC token granted to the whole workflow** · level: `warning` · checks: each workflow

**Why it matters.** `id-token: write` at the top level lets every job request a cloud login token, not just the deploy job.

**How to fix.** Grant `id-token: write` only in the permissions of the job that logs in to the cloud.

**Automatic fix.** No: Move `id-token: write` to the permissions of the jobs that log in to the cloud.

Not compliant:

```yaml
permissions:
  contents: read
  id-token: write
```

Compliant:

```yaml
permissions:
  contents: read
jobs:
  deploy:
    permissions:
      contents: read
      id-token: write
```

References:

- https://docs.github.com/en/actions/reference/workflows-and-actions/workflow-syntax
- https://docs.github.com/en/actions/concepts/security/openid-connect

### GHA-017

**Actions are not kept up to date** · level: `warning` · checks: repository

**Why it matters.** Pinned SHAs never change by themselves, so security fixes in actions are missed unless something updates them.

**How to fix.** Add .github/dependabot.yml with `package-ecosystem: github-actions` (or a Renovate config).

**Automatic fix.** Adds a `github-actions` entry to .github/dependabot.yml (creating the file if needed).

Not compliant:

```yaml
# .github/dependabot.yml missing, or only:
- package-ecosystem: nuget
```

Compliant:

```yaml
# .github/dependabot.yml
version: 2
updates:
  - package-ecosystem: github-actions
    directory: /
    schedule:
      interval: weekly
```

References:

- https://docs.github.com/en/code-security/dependabot/working-with-dependabot/keeping-your-actions-up-to-date-with-dependabot

### GHA-018

**Workflow changes are not reviewed by code owners** · level: `warning` · checks: repository

**Why it matters.** Anyone with write access can change a workflow, and with it what runs with your secrets.

**How to fix.** Add a CODEOWNERS file (root, .github/ or docs/) with an entry covering /.github/workflows/, and require code owner review in branch protection.

**Automatic fix.** Adds `/.github/workflows/ <owners>` to CODEOWNERS when the code owner is given.

Not compliant:

```yaml
# no CODEOWNERS file
```

Compliant:

```yaml
# .github/CODEOWNERS
/.github/workflows/  @your-org/security-team
```

References:

- https://docs.github.com/en/repositories/managing-your-repositorys-settings-and-features/customizing-your-repository/about-code-owners
- https://docs.github.com/en/actions/reference/security/secure-use

## Example: eShopOnWeb

`cloudsmell guardrails https://github.com/dotnet-architecture/eShopOnWeb` (commit 4da8212, checked 2026-12-06) found 17 issues in its 2 workflows: 7 errors (unpinned actions, no token permissions) and 10 warnings (deprecated `actions/checkout@v2` and `actions/setup-dotnet@v1`, checkout keeps the token, no job timeouts, Dependabot only for NuGet, no CODEOWNERS). Each was confirmed by hand against the repository's files.

`--fix` fixes 16 of them, and all 17 with a code owner (`--codeowners`, or the box on the Fix page): it pins and upgrades both actions (and flags that `setup-dotnet` v6 no longer accepts `include-prerelease`), adds permissions, timeouts and `persist-credentials: false`, and adds github-actions to Dependabot. In `richnav.yml` the token goes to `microsoft/RichCodeNavIndexer`, which its documentation says uses it only to read the repository, so `contents: read` is enough.

## Limits

- Static checks on the YAML: the tool does not run workflows or follow composite actions and reusable workflows into other repositories.
- GHA-007 recognises common token formats (GitHub, AWS, Slack, Google, npm, private keys); a password typed in plain text with no known format is not detected.
- GHA-015 recognises deprecated versions only when the action is referenced by tag (e.g. `@v2`); a SHA-pinned action is assumed to be kept current by Dependabot (GHA-017).
- Line numbers are found by matching the text and point to the first matching line.
