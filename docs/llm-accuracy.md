# LLM fixer accuracy

How well the LLM fixer (the **Fix All** button) fixes cloud smells, measured on a fixed test set, and how much the worked examples help. Model: `gemini-3.5-flash-lite` (provider setting `openai`), up to 3 attempts per file, measured 2026-12-06.

## How the LLM is taught

The model is not retrained (fine-tuning is not available for these hosted models and would tie us to one model). It is taught inside each request, which works with any model:

1. **Instructions** (system prompt): keep behaviour, change only what is needed, answer with SEARCH/REPLACE edits.
2. **Rule guidance**: for each smell found, the fix pattern with the service's limits (e.g. BatchGetItem 100 keys and UnprocessedKeys, SendMessageBatch 10 entries and Failed).
3. **Worked examples (few-shot)**: realistic before/after fixes written like a senior engineer would (`oracle/fix_examples.py`: one per rule and language, 12 in all, each verified by `tests/test_fix_examples.py`). Fix All sends only the CS-001 example for the file's language (one per request): the results below show that is where examples help.
4. **Verification loop**: every answer is re-scanned and parsed; an answer that does not parse, leaves the smell, or adds a new one is rejected and the model is told why (up to 3 attempts). Nothing unverified is accepted.

## Test set

35 files with 80 cloud smells, in four languages:

- 25 benchmark tasks (`tests/fixtures/naive/task001..025`): tutorial-style Python solutions with smells. Each has its own tests, so a fix can be checked for **correct behaviour**, not just for the smell going away.
- The sample "bad apps" (`examples/*bad_app`): Python, TypeScript, Java and C#.

## Conditions compared

| Column | Worked examples | CS-001 order guidance | Notes |
|--------|-----------------|-----------------------|-------|
| zero-shot | none | yes | final prompt without examples |
| few-shot | CS-001 only (1 per request) | yes | **final setting used by Fix All** |
| zero-shot-v1 | none | no | first round |
| few-shot-all | all rules (up to 3 per request) | no | first round |

## Results

| Measure | zero-shot | few-shot | zero-shot-v1 | few-shot-all |
|---------|---:|---:|---:|---:|
| Issues fixed (re-scan confirms) | 96.2% (77/80) | 91.2% (73/80) | 96.2% (77/80) | 92.5% (74/80) |
| Tasks whose tests pass after the fix | 84.0% (21/25) | 92.0% (23/25) | 88.0% (22/25) | 96.0% (24/25) |
| Tasks fully fixed **and** tests pass | 80.0% (20/25) | 88.0% (22/25) | 88.0% (22/25) | 88.0% (22/25) |
| Fixes that broke passing tests | 3 | 2 | 3 | 1 |
| Cloud API calls (tasks that pass) | 4688 → 153 | 5306 → 172 | 5521 → 129 | 5932 → 151 |
| LLM requests | 45 | 45 | 45 | 47 |
| Tokens (in + out) | 50,594 | 64,061 | 44,436 | 75,720 |
| Tokens per fixed issue | 657 | 877 | 577 | 1,023 |

### By rule

| Rule | zero-shot | few-shot | zero-shot-v1 | few-shot-all |
|------|---:|---:|---:|---:|
| CS-001 | 90.0% (27/30) | 76.7% (23/30) | 90.0% (27/30) | 80.0% (24/30) |
| CS-003 | 100.0% (18/18) | 100.0% (18/18) | 100.0% (18/18) | 100.0% (18/18) |
| CS-004 | 100.0% (32/32) | 100.0% (32/32) | 100.0% (32/32) | 100.0% (32/32) |

### By language

| Language | zero-shot | few-shot | zero-shot-v1 | few-shot-all |
|------|---:|---:|---:|---:|
| C# | 100.0% (7/7) | 100.0% (7/7) | 100.0% (7/7) | 100.0% (7/7) |
| Java | 83.3% (5/6) | 66.7% (4/6) | 83.3% (5/6) | 83.3% (5/6) |
| Python | 98.3% (58/59) | 94.9% (56/59) | 98.3% (58/59) | 94.9% (56/59) |
| TypeScript | 87.5% (7/8) | 75.0% (6/8) | 87.5% (7/8) | 75.0% (6/8) |

## What the numbers say

- **Which fixes count.** "Issues fixed" only says the smell is gone. The stricter measure is **"tests pass after the fix"**: the 25 benchmark tasks have their own tests, so a fix that changes behaviour (for example returns items in a different order) is caught. A fix that removes the smell but breaks the code is worse than no fix.
- **Worked examples make fixes more correct.** In both rounds, sending a worked example raised the share of tasks whose tests still pass (88% → 96% in round 1, 84% → 92% in round 2) and cut the number of fixes that broke working code (3 → 1, 3 → 2).
- **Without examples, slightly more smells are removed** (96% vs 91-92% of issues), but some of those "fixes" break the code. With examples the model more often leaves a hard case unfixed, which Fix All then reports as "could not fix" instead of hiding it.
- **All the misses are CS-001 (N+1 calls).** CS-003 (pagination) and CS-004 (client per call) were fixed 100% of the time in every condition. The broken fixes were mostly about order: batch APIs return items in any order, and the task asks for request order.
- **Token cost.** Sending examples for every rule cost 70% more tokens than none; sending only the CS-001 example (the final setting) costs about 27% more. CS-003 and CS-004 examples were dropped because they added tokens without improving results.
- **Run-to-run variation.** The model is not deterministic: the same zero-shot prompt broke 3 tasks in both rounds, but not the same 3. With 25 tasks, a difference of one or two tasks is within that noise; the conclusions above are the ones that held in both rounds.

**Setting used by Fix All:** worked example for CS-001 only (one example per request, for the file's language). In the product, Fix All also shows every change for review before anything is committed, because the tests that catch behaviour changes here exist only for the benchmark tasks.

**Model.** These numbers are for `gemini-3.5-flash-lite` (free tier). A stronger model is expected to do better; re-run the commands below after changing the model in `.cloudcostguard.yml` to measure it.

## Per file

| File | Language | zero-shot | few-shot | zero-shot-v1 | few-shot-all |
|------|----------|---|---|---|---|
| `task001` | Python | 2/2 fixed, tests pass | 2/2 fixed, tests pass | 2/2 fixed, tests fail | 2/2 fixed, tests pass |
| `task002` | Python | 1/1 fixed, tests pass | 1/1 fixed, tests pass | 1/1 fixed, tests pass | 1/1 fixed, tests pass |
| `task003` | Python | 2/2 fixed, tests pass | 2/2 fixed, tests pass | 2/2 fixed, tests pass | 2/2 fixed, tests pass |
| `task004` | Python | 2/2 fixed, tests pass | 2/2 fixed, tests pass | 2/2 fixed, tests pass | 2/2 fixed, tests pass |
| `task005` | Python | 2/2 fixed, tests pass | 2/2 fixed, tests pass | 2/2 fixed, tests pass | 2/2 fixed, tests pass |
| `task006` | Python | 2/2 fixed, tests pass | 2/2 fixed, tests pass | 2/2 fixed, tests pass | 2/2 fixed, tests pass |
| `task007` | Python | 2/2 fixed, tests pass | 2/2 fixed, tests pass | 2/2 fixed, tests pass | 2/2 fixed, tests pass |
| `task008` | Python | 2/2 fixed, tests fail | 2/2 fixed, tests pass | 2/2 fixed, tests pass | 2/2 fixed, tests pass |
| `task009` | Python | 2/2 fixed, tests pass | 2/2 fixed, tests pass | 2/2 fixed, tests pass | 2/2 fixed, tests pass |
| `task010` | Python | 1/2 fixed, tests pass | 1/2 fixed, tests fail | 2/2 fixed, tests pass | 1/2 fixed, tests pass |
| `task011` | Python | 2/2 fixed, tests fail | 2/2 fixed, tests pass | 2/2 fixed, tests pass | 2/2 fixed, tests pass |
| `task012` | Python | 2/2 fixed, tests pass | 2/2 fixed, tests pass | 2/2 fixed, tests pass | 2/2 fixed, tests pass |
| `task013` | Python | 2/2 fixed, tests pass | 2/2 fixed, tests pass | 2/2 fixed, tests pass | 2/2 fixed, tests pass |
| `task014` | Python | 2/2 fixed, tests pass | 2/2 fixed, tests pass | 2/2 fixed, tests pass | 2/2 fixed, tests pass |
| `task015` | Python | 2/2 fixed, tests pass | 2/2 fixed, tests pass | 2/2 fixed, tests pass | 2/2 fixed, tests pass |
| `task016` | Python | 2/2 fixed, tests pass | 2/2 fixed, tests pass | 2/2 fixed, tests pass | 2/2 fixed, tests pass |
| `task017` | Python | 2/2 fixed, tests pass | 1/2 fixed, tests fail | 2/2 fixed, tests pass | 1/2 fixed, tests pass |
| `task018` | Python | 2/2 fixed, tests pass | 2/2 fixed, tests pass | 2/2 fixed, tests pass | 2/2 fixed, tests pass |
| `task019` | Python | 2/2 fixed, tests pass | 2/2 fixed, tests pass | 2/2 fixed, tests pass | 2/2 fixed, tests pass |
| `task020` | Python | 2/2 fixed, tests pass | 2/2 fixed, tests pass | 2/2 fixed, tests pass | 2/2 fixed, tests pass |
| `task021` | Python | 2/2 fixed, tests pass | 2/2 fixed, tests pass | 2/2 fixed, tests pass | 2/2 fixed, tests pass |
| `task022` | Python | 4/4 fixed, tests fail | 4/4 fixed, tests pass | 4/4 fixed, tests pass | 4/4 fixed, tests pass |
| `task023` | Python | 3/3 fixed, tests pass | 3/3 fixed, tests pass | 3/3 fixed, tests pass | 3/3 fixed, tests pass |
| `task024` | Python | 2/2 fixed, tests pass | 2/2 fixed, tests pass | 2/2 fixed, tests fail | 2/2 fixed, tests pass |
| `task025` | Python | 2/2 fixed, tests fail | 1/2 fixed, tests pass | 2/2 fixed, tests fail | 2/2 fixed, tests fail |
| `bad_app/cleanup.py` | Python | 1/1 fixed | 1/1 fixed | 1/1 fixed | 1/1 fixed |
| `bad_app/handler.py` | Python | 3/3 fixed | 3/3 fixed | 2/3 fixed | 2/3 fixed |
| `bad_app/orders_repo.py` | Python | 3/3 fixed | 3/3 fixed | 3/3 fixed | 3/3 fixed |
| `ts_bad_app/azureArchive.ts` | TypeScript | 2/3 fixed | 2/3 fixed | 3/3 fixed | 2/3 fixed |
| `ts_bad_app/handler.ts` | TypeScript | 3/3 fixed | 2/3 fixed | 2/3 fixed | 2/3 fixed |
| `ts_bad_app/ordersRepo.ts` | TypeScript | 2/2 fixed | 2/2 fixed | 2/2 fixed | 2/2 fixed |
| `java_bad_app/InvoiceStore.java` | Java | 2/2 fixed | 1/2 fixed | 2/2 fixed | 2/2 fixed |
| `java_bad_app/OrderArchiver.java` | Java | 3/4 fixed | 3/4 fixed | 3/4 fixed | 3/4 fixed |
| `cs_bad_app/CartStore.cs` | C# | 3/3 fixed | 3/3 fixed | 3/3 fixed | 3/3 fixed |
| `cs_bad_app/OrderFunction.cs` | C# | 4/4 fixed | 4/4 fixed | 4/4 fixed | 4/4 fixed |

## How to reproduce

```bash
python -m bench.llm_accuracy run --condition zero-shot
python -m bench.llm_accuracy run --condition few-shot
python -m bench.llm_accuracy report
```

Results vary a little between runs (the model is not deterministic), and between models; re-run after changing the model in `.cloudcostguard.yml`. Raw results, including every fixed file, are in `reports/llm-accuracy/`.

