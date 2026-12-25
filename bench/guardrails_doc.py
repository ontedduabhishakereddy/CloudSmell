"""Generate docs/guardrails.md from the rule definitions (cloudsmell_polyglot/workflow_audit.py) and the
automatic fixes (cloudsmell_polyglot/workflow_fix.py).

    python -m bench.guardrails_doc
"""

import json
from pathlib import Path

from cloudsmell_polyglot.workflow_audit import RULES
from cloudsmell_polyglot.workflow_fix import AUTO_FIX, MANUAL

ROOT = Path(__file__).resolve().parents[1]

EX = {
"GHA-001": ("- uses: actions/checkout@v4", "- uses: actions/checkout@11d5960a326750d5838078e36cf38b85af677262 # v4.4.0"),
"GHA-002": ("on: [push]\njobs: ...            # no permissions key", "on: [push]\npermissions:\n  contents: read"),
"GHA-003": ("on: pull_request_target", "on: pull_request"),
"GHA-004": ("- run: echo \"${{ github.event.pull_request.title }}\"", "- run: echo \"$TITLE\"\n  env:\n    TITLE: ${{ github.event.pull_request.title }}"),
"GHA-005": ("- uses: actions/checkout@<sha>", "- uses: actions/checkout@<sha>\n  with:\n    persist-credentials: false"),
"GHA-006": ("jobs:\n  build:\n    runs-on: ubuntu-latest", "jobs:\n  build:\n    runs-on: ubuntu-latest\n    timeout-minutes: 15"),
"GHA-007": ("env:\n  AWS_ACCESS_KEY_ID: AKIAIOSFODNN7EXAMPLE", "env:\n  AWS_ACCESS_KEY_ID: ${{ secrets.AWS_ACCESS_KEY_ID }}"),
"GHA-008": ("- run: curl -sSL https://example.com/install.sh | bash", "- run: |\n    curl -sSLo tool.tar.gz https://example.com/releases/v1.4.2/tool.tar.gz\n    echo \"<sha256>  tool.tar.gz\" | sha256sum -c -"),
"GHA-009": ("container: node:20\nservices:\n  db:\n    image: postgres:16", "container: node@sha256:<digest>\nservices:\n  db:\n    image: postgres@sha256:<digest>"),
"GHA-010": ("on: pull_request\njobs:\n  test:\n    runs-on: [self-hosted, linux]", "on: pull_request\njobs:\n  test:\n    runs-on: ubuntu-latest"),
"GHA-011": ("on:\n  issue_comment:\njobs:\n  deploy: ...   # acts on any comment", "on:\n  issue_comment:\njobs:\n  deploy:\n    if: github.event.comment.author_association == 'OWNER'"),
"GHA-012": ("env:\n  ACTIONS_ALLOW_UNSECURE_COMMANDS: true", "- run: echo \"MY_VAR=value\" >> \"$GITHUB_ENV\""),
"GHA-013": ("jobs:\n  call:\n    uses: org/repo/.github/workflows/deploy.yml@<sha>\n    secrets: inherit", "jobs:\n  call:\n    uses: org/repo/.github/workflows/deploy.yml@<sha>\n    secrets:\n      DEPLOY_KEY: ${{ secrets.DEPLOY_KEY }}"),
"GHA-014": ("on: pull_request_target\n...\n- uses: actions/checkout@<sha>\n  with:\n    ref: ${{ github.event.pull_request.head.sha }}", "on: pull_request          # untrusted code runs without secrets\n...\n- uses: actions/checkout@<sha>"),
"GHA-015": ("- uses: actions/upload-artifact@v3", "- uses: actions/upload-artifact@<sha> # v4"),
"GHA-016": ("permissions:\n  contents: read\n  id-token: write", "permissions:\n  contents: read\njobs:\n  deploy:\n    permissions:\n      contents: read\n      id-token: write"),
"GHA-017": ("# .github/dependabot.yml missing, or only:\n- package-ecosystem: nuget", "# .github/dependabot.yml\nversion: 2\nupdates:\n  - package-ecosystem: github-actions\n    directory: /\n    schedule:\n      interval: weekly"),
"GHA-018": ("# no CODEOWNERS file", "# .github/CODEOWNERS\n/.github/workflows/  @your-org/security-team"),
}

out = []
w = out.append
w("# Guardrails: GitHub Actions security rules\n")
w("CloudCostGuard checks GitHub Actions workflows against **%d security rules**. "
  "Every rule is based on official GitHub documentation (linked under each rule) "
  "or on the OpenSSF Scorecard checks published on GitHub.\n" % len(RULES))
w("The rules live in `cloudsmell_polyglot/workflow_audit.py`; this page explains each one. "
  "A test (`tests/test_workflow_security.py`) fails if a rule is missing from this page or its links change.\n")
w("## How to run the check\n")
w("| Where | How |\n|-------|-----|")
w("| Any GitHub repository | `cloudsmell guardrails https://github.com/<owner>/<repo>` (set `GITHUB_TOKEN` for private repositories) |")
w("| A local checkout | `cloudsmell guardrails path/to/repo` |")
w("| Web UI | **Guardrails** page → *Check a GitHub repository*: paste the link |")
w("| This repository | `pytest tests/test_workflow_security.py` (our own workflows and the CI template must pass every workflow rule) |\n")
w("Only the workflow files (`.github/workflows/*.yml`), `dependabot.yml`, Renovate config and `CODEOWNERS` are downloaded. "
  "The command exits with code 1 when an **error** rule fails, so it can gate CI. **Warnings** are reported but do not fail.\n")
fixrun = json.loads((ROOT / "reports/guardrails/autofix-real-repos.json").read_text())
fixed_all = sum(r["fixed"] for r in fixrun["repos"])
found_all = sum(r["findings"] for r in fixrun["repos"])
err_before = sum(r["before"]["errors"] for r in fixrun["repos"])
err_after = sum(r["after"]["errors"] for r in fixrun["repos"])
w("## Fixing the findings automatically\n")
w("Most findings can be fixed without a human decision. The fixer makes exact text edits (no AI), so comments and "
  "formatting stay as they were, and it never commits by itself:\n")
w("| Where | How |\n|-------|-----|")
w("| Web UI | **Scan** a GitHub repository (or **Guardrails** → *Check a GitHub repository*) → **Fix workflows**. "
  "The Fix page shows progress, every change as a diff, and **Commit & Raise PR**, exactly like Fix All for code. |")
w("| A local checkout | `cloudsmell guardrails path/to/repo --fix [--timeout-minutes 30] [--codeowners @org/team]` (edits the files in place) |")
w("| Any GitHub repository | `cloudsmell guardrails https://github.com/<owner>/<repo> --fix` prints the changes as a diff |")
w("| API | `POST /api/guardrails/fix` with `{\"files\": {...}, \"repository\": {...}}`: a background job with the same result as Fix All |\n")
w("A change is kept only if the file is still valid YAML, the finding is gone and no new finding appears "
  "(the file is audited again after each rule's edits). Tags are resolved to commit SHAs through git's public endpoint, "
  "which has no API rate limit; `GITHUB_TOKEN` is used for private actions.\n")
w("Token permissions (GHA-002): the workflow gets `contents: read`, and each job that needs more gets its own "
  "`permissions:` block. The scopes are read from what the job runs (git push, releases, `gh pr`, code scanning, Pages, "
  "cloud login) and from a list of known actions with the scopes their documentation asks for "
  "(`KNOWN_TOKEN_ACTIONS` in `cloudsmell_polyglot/workflow_fix.py`). If a job hands the token to an action that is not "
  "in the list, or to a script, its needs cannot be known and the workflow is left as it is.\n")
w(f"On the {len(fixrun['repos'])} public repositories with workflows from the results below (checked {fixrun['checked']}, "
  f"no code owner given), it fixed **{fixed_all} of {found_all} findings ({100 * fixed_all / found_all:.0f}%)** "
  f"and errors went from {err_before} to {err_after}. All 80 rewritten shell scripts pass `bash -n`.\n")
w("| Rule | Fixed automatically | What it does / why not |\n|------|---------------------|------------------------|")
for r in RULES.values():
    got = fixrun["per_rule"].get(r.id)
    count = f"{got[0]} of {got[1]}" if got else "none found here"
    if r.id == "GHA-018" and not fixrun["codeowners"]:
        count = f"when a code owner is given; {got[1] if got else 0} found, none given in this run"
    if r.id in AUTO_FIX:
        w(f"| {r.id} | yes ({count}) | {AUTO_FIX[r.id]} |")
    else:
        w(f"| {r.id} | no | {MANUAL.get(r.id, 'needs a human decision')} |")
w("")
w("## Summary\n")
w("| Rule | Title | Level | Checks |\n|------|-------|-------|--------|")
for r in RULES.values():
    w(f"| [{r.id}](#{r.id.lower()}) | {r.title} | {r.severity} | {'each workflow file' if r.scope == 'workflow' else 'the repository'} |")
w("")
w("**%d errors** (fail the check) and **%d warnings**. Rules GHA-001 to GHA-016 check each workflow file; "
  "GHA-017 and GHA-018 check repository files and run only when the repository has workflows.\n"
  % (sum(r.severity == 'error' for r in RULES.values()), sum(r.severity == 'warning' for r in RULES.values())))
w("## Rules\n")
for r in RULES.values():
    bad, good = EX[r.id]
    w(f"### {r.id}\n")
    w(f"**{r.title}** · level: `{r.severity}` · checks: {'each workflow' if r.scope == 'workflow' else 'repository'}\n")
    w(f"**Why it matters.** {r.why}\n")
    w(f"**How to fix.** {r.fix}\n")
    w(f"**Automatic fix.** {AUTO_FIX[r.id] if r.id in AUTO_FIX else 'No: ' + MANUAL.get(r.id, 'needs a human decision')}\n")
    w("Not compliant:\n\n```yaml\n" + bad + "\n```\n")
    w("Compliant:\n\n```yaml\n" + good + "\n```\n")
    w("References:\n")
    for u in r.docs:
        w(f"- {u}")
    w("")
w("## Example: eShopOnWeb\n")
w("`cloudsmell guardrails https://github.com/dotnet-architecture/eShopOnWeb` (commit 4da8212, checked 2026-12-06) "
  "found 17 issues in its 2 workflows: 7 errors (unpinned actions, no token permissions) and 10 warnings "
  "(deprecated `actions/checkout@v2` and `actions/setup-dotnet@v1`, checkout keeps the token, no job timeouts, "
  "Dependabot only for NuGet, no CODEOWNERS). Each was confirmed by hand against the repository's files.\n")
w("`--fix` fixes 16 of them, and all 17 with a code owner (`--codeowners`, or the box on the Fix page): it pins and "
  "upgrades both actions (and flags that `setup-dotnet` v6 no longer accepts `include-prerelease`), adds permissions, "
  "timeouts and `persist-credentials: false`, and adds github-actions to Dependabot. In `richnav.yml` the token goes "
  "to `microsoft/RichCodeNavIndexer`, which its documentation says uses it only to read the repository, so "
  "`contents: read` is enough.\n")
w("## Limits\n")
w("- Static checks on the YAML: the tool does not run workflows or follow composite actions and reusable workflows into other repositories.")
w("- GHA-007 recognises common token formats (GitHub, AWS, Slack, Google, npm, private keys); a password typed in plain text with no known format is not detected.")
w("- GHA-015 recognises deprecated versions only when the action is referenced by tag (e.g. `@v2`); a SHA-pinned action is assumed to be kept current by Dependabot (GHA-017).")
w("- Line numbers are found by matching the text and point to the first matching line.")


def main() -> None:
    (ROOT / "docs/guardrails.md").write_text("\n".join(out) + "\n", encoding="utf-8")
    print("wrote docs/guardrails.md")


if __name__ == "__main__":
    main()
