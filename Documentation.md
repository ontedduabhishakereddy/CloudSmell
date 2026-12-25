### What CloudSmell is

CloudSmell helps a code reviewer spot patterns that can make a cloud application do unnecessary work. Its static analyzer points to the exact line. The reviewer then decides whether the code is fine or needs to change.

**Example:** a loop that calls a storage service once for each order can generate many requests as order volume grows. CloudSmell flags that call. The reviewer decides whether each request is needed or whether one batch operation would do the same job.

### Uses

| Use | How CloudSmell helps |
|---|---|
| **Reviewing cloud code** | Flags cloud SDK calls inside loops, clients created repeatedly, and operations that may read only the first page of results. |
| **Checking GitHub automation** | On GitHub scans, a separate GitHub Actions check examines workflow and repository settings. |
| **Reviewing before you merge** | Scan uploaded files, a pasted snippet or a public GitHub repository, and review the findings first. |
| **Getting fix suggestions** | Generate proposed fixes for code findings, workflow findings or both, and compare them with the original. |
| **Proposing changes on GitHub** | For GitHub scans, turn selected fixes into a pull request that others can review. |
| **Continuing earlier reviews** | History links each scan to its fix jobs and recorded pull request information. |
| **Trying the analyzer first** | Built-in samples let you see how it behaves before using your own code or credentials. |

**Supported languages:** Python, TypeScript, Java and C#.

### Advantages

- **Points to a specific place.** Every finding lists its rule, severity, file and line, so you read a concrete call site instead of searching a whole codebase.
- **Keeps the decision with you.** CloudSmell flags and explains. It never decides that a request is wasteful.
- **Covers code and automation.** Application code and GitHub Actions are checked separately, so you can review each kind of change on its own.
- **Fixes are proposals, not silent edits.** The Fix page shows each proposed edit and the outcome for each finding, and you choose what to publish.
- **Checks its own code fixes.** Proposed code changes are parsed and scanned again. A finding that fails verification stays open instead of being counted as fixed.
- **Works for several kinds of input.** Samples, uploads, pasted snippets and GitHub repositories all go through the same review flow.
- **Easy to try.** The built-in samples need no GitHub account, cloud account or AI key.
- **Runs on your own computer.** AI fixes and publishing to GitHub happen only when you choose them, and source files go through a redaction step before reaching the AI model.

### Benefits

**For the reviewer**

- Review starts at a concrete line, so you spend less time hunting for problem spots.
- Clear severity levels (errors and warnings) help you decide what to look at first.
- You can compare original and proposed code side by side before accepting anything.

**For the team**

- Workflow and application-code changes can be reviewed separately.
- History lets anyone reopen a past scan and continue where the team left off.
- Pull requests carry the fixes through your normal review process.

**For the application**

- Spotting repeated or unnecessary cloud calls early gives you the chance to cut avoidable requests before they grow with usage.
- Fixes are checked by re-scanning, and you can run your project’s own tests on top.

### How it works

```text
Source code  →  1. Scan  →  2. Read the outcome  →  3. Choose a fix  →  4. Review and publish
```

1. **Scan.** The analyzer reads supported files and applies its active rules. GitHub scans also check workflows.
2. **Read the outcome.** Active findings appear at the top of the results. A clean result names the files that were checked.
3. **Choose a fix.** The AI code fixer handles code findings and the GitHub Actions fixer uses rule-based edits. Either, or both, can be selected when available.
4. **Review and publish.** Inspect the diff and run your own tests. For GitHub scans, the pull request flow checks access, previews the selected files and, after your approval, creates a commit on a new branch and requests review. For uploaded files or samples, download the result instead.

### Reading your results

| Term | What it means |
|---|---|
| **Clean result** | No active findings. The result names the files that were checked. |
| **Zero supported files** | The code check could not assess the input. This is not a clean result. |
| **Limited coverage** | Some content was skipped, or the repository download was truncated. |
| **Waiver** | A recorded exception. A waived match is not counted as an active finding. |
| **Code clean, workflow findings** | A clean code result can still come with GitHub Actions findings. |

### What a clean scan does and doesn’t tell you

A clean scan means the active rules found **no unwaived matches in the source files they checked**. Static rules cannot establish actual cloud spend, prove that every code path is correct, or guarantee that every workflow is secure.

- To **measure savings**, use your cloud provider’s billing data.
- To **check behaviour after a change**, use your application’s tests.

### Where your data goes

- The app runs on the computer hosting its backend.
- Saved scans can include source text and results, stored under `.ccg-data/history`. Completed fixes are kept under `.ccg-data/fix-results`.
- Provider credentials are kept in `.env`.
- An AI fix uses the configured external model. Publishing sends approved files to GitHub.

Keep the `.ccg-data` folders and `.env` private.