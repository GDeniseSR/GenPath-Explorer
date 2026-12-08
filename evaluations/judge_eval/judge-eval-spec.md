# Layer 2 Evaluation: Verification & Error-Detection Benchmark (v2)

Evaluates `check` + `judge` (`src/explanation/graph.py`) against the acceptance targets of `modulo-explicacion.md`: critical recall ≥ 90 %, serious ≥ 80 %, minor ≥ 60 %, from a synthetic dataset with ≥ 20 errors per category. It also measures false positives on clean texts.

Everything that needs a language model for the dataset goes through ChatGPT's normal web interface (copy and paste). The scripts write the prompts and check the replies, so no API key is needed for the dataset. Code lives in `judge_eval/build_dataset/`.

## 1. Workflow

| # | Step | Command | You do |
| --- | ------ | --------- | -------- |
| 1 | Generate N explanations from the **API request forms** in `datasets/generation_configs.json` (PUT settings, then POST `/explanation/{dataset_id}?refresh=true`, SSE) | `collect` | Start the backend; fill in `dataset_id` and `request` of each base |
| 2 | Extract `facts`, the four sections (tags back to `<pw>ID</pw>`) and the errors the system left | (same command) | – |
| 3 | One prompt per base: facts as the generator saw them + text + detected errors, asking for minimal corrections | `golden-prompts` | Paste each `prompts/golden/<base>.md` into ChatGPT |
| 4 | Corrected sections come back as JSON | `golden-ingest` | Save the reply in `replies/golden/<base>.json` (`golden-prompts` creates the blank file). **Review its `changes` list by hand**, then run `golden-apply` (see section 2) |
| 5 | Plan the errors (K texts per base) from `datasets/error_catalog.json` and write one prompt per text | `plan`, `perturb-prompts` | Paste `prompts/perturb/<guide>.md` |
| 6 | Perturbed sections + error manifest come back as JSON | `perturb-ingest` | Save the reply in `replies/perturb/<guide>.json` |
| 7 | Validation. Problems become `<guide>.fix.md` (golden: `<base>.fix.md`) | `perturb-ingest` again | Paste the fix prompt in the **same** chat, save the new reply, repeat |

`golden-apply` is run between steps 4 and the ingest whenever a `changes` list was edited by hand.

Steps 4 and 7 loop until `golden_bases.json` and `judge_dataset.json` are written. `status` shows where each base is. Run from the repository root: `python -m evals.detector_dataset <command>` (`--root evals` by default).

Work files (`evals/work/detector_dataset/`): `raw/`, `drafts/`, `prompts/`, `replies/`, `plan.json`. Final files (`evals/datasets/`): `golden_bases.json`, `judge_dataset.json`.

Notes for steps 1-2: the backend's `TIME_BUDGET_SECONDS` (60 s) must be raised while collecting, or sections will be filled by code (`ran_out_of_time` is printed). `use_fallback` is off in the default config so that the generator is the one you chose.

**Request body**: put the fields shared by all bases in `default_request` and only the differences in each base's `request`. Fields with a default in `ComparisonFilters` can be left out. If a required one is missing, `collect` prints the endpoint's 422 message.

**Several explanations per config**: each entry of `bases` has an optional `"count"` (default 1). With `"count": 3` and `"base_id": "medium_a"`, `collect` makes three separate generations (`refresh=true`, same request form) named `medium_a_01`, `medium_a_02`, `medium_a_03`. With `count` 1 the id is unchanged. The ids must stay unique after expanding.

The catalog counts are fixed (99 errors), so more bases means fewer errors per text. If you grow the number of bases, raise the `count` of each error type (or lower `per_base`) to keep 4-5 errors per text.

## 2. Golden bases (steps 3-4)

Eight bases (`small`, `medium`, `big`, `edge_cases`, two each). Sizes matter: `MIN_COVERAGE` is 0.9 over pathways plus recurring genes, so **a base needs ≥ 10 required items to accept a single omission** (`small` bases only host `coverage_below_threshold`). Use ≥ 6 recurring genes in `medium`/`big`/`edge_cases` so `secondary_gene_omission` has targets. `edge_cases`: `pvalue` source, short cell types, negative NES, tiny p-values, comma decimals, Unicode minus.

A corrected base is accepted when:

1. The reply parses and has the four sections.
2. After `normalize_tags`, `check_explanation` returns **0 errors**, with no malformed tags and no H1/H2 titles.
3. Each section keeps ≥ `golden_min_similarity` (0.5) similarity with the generated text (minimal edits, same style).

### Manual review of the changes (what was done)

ChatGPT's reply has two parts: `sections` (the corrected text) and `changes` (a list of `{section, before, after, reason}`, its own summary of what it edited). That summary is incomplete and the sections can contain edits that it never lists, so **the golden replies were reviewed by hand on the `changes` list, and the list is the source of truth**:

- **Rejected change**: the entry was deleted from `changes`. The sentence goes back to the original generated text.
- **Modified change**: the `after` of the entry was rewritten by hand. That text is what ends up in the golden section.
- **Accepted change**: the entry was left as it was.
- `reason` was **not** updated when an `after` was edited (the reasons are ChatGPT's and may no longer describe the final text).
- 8 of the 10 golden replies were edited this way; `gobp_synthetic_brain_3` has the most edits.

After reviewing, `golden-apply` (no arguments = every base with a reply; or `golden-apply <base_id> ...`) rebuilds the `sections` of each reply as *original text + the `changes` of the list*: each `before` is replaced by its `after`. A `before` that is not literal in the original is matched to the most similar sentence (≥ 0.75, a warning is printed); if none is found the base is not written and the problem is listed. The previous reply is saved as `<base>.json.bak`. Then `golden-ingest` validates as usual.

Consequences:

- Anything ChatGPT changed in `sections` but did not list in `changes` is **reverted** by `golden-apply`. If that revert leaves errors in the text, `golden-ingest` rejects the base: add the missing entry to `changes` (or fix the sentence) and apply again.
- Do not edit `sections` by hand: `golden-apply` overwrites them. Edit `changes`.
- `golden_bases.json` keeps the reviewed `changes` list, so it documents which edits of the generated text were accepted, modified or rejected.

Findings of the system that are still in the text only print a warning (they may be judge false positives). The judge is **not** used to certify the golden bases, so the false-positive rate is not biased downwards. Adjudicate the judge's findings on them by hand during the evaluation.

## 3. Error catalog (`datasets/error_catalog.json`)

One entry per fine-grained `error_type`. It is the only place to change the taxonomy.

| Field | Meaning |
| --- | --- |
| `severity`, `check`, `accepted_checks` | The `ExplanationError` the verifier should produce (`check` is canonical; any of `accepted_checks` counts as a hit) |
| `detector` | `code` (`checks.py`), `judge`, or `probe` (documented limitation, reported separately) |
| `mode` | `inject` (text changes, has `excerpt`), `omit_entity` (a pathway/gene disappears), `omit_coverage` (enough items disappear to go below 90 %), `omit_detail` (a detail disappears, tags stay) |
| `count`, `sections` | How many of them in the dataset, and where they may go (omissions take the section from the code rule: `same` → `similarities`, other patterns → `differences`, genes → `common_genes`, coverage → `null`) |
| `target_pool` | What the planner removes (`pathway_non_specific`, `pathway_specific`, `gene_top`, `gene_secondary`, `pathway_mixed_or_opposite`) |
| `entity_kind`, `entity_tagged` | The error invents a name; ChatGPT must return it in `entity` |
| `post_conditions` | Extra programmatic checks (`numbers_changed`, `direction_words_changed`, `detail_removed`, `cell_type_mentions_decreased`, `excerpt_repeated`) |
| `instruction`, `example` | Text shown to ChatGPT |

Current counts: **37 critical, 36 serious, 26 minor = 99 errors** in `per_base × 8 = 24` texts (4 to 5 per text). The loader refuses a catalog with fewer than 20 per severity.

Changes from v1 of this spec: `swapped_nes` and `swapped_significance` are 1 case each (probes: the judge does not see NES or p-values, and the code only checks that a number exists, so the result is known); `partial_pathway_direction_omission` is a probe (the judge's `completeness` findings are always reported as `minor`); everything else keeps its count. The probes are reported on their own and **excluded from the acceptance recall**.

## 4. Planner (step 5)

`plan` assigns errors to texts deterministically (`seed` in the catalog) and writes `plan.json`:

- Omission-like errors first, each with explicit **targets** chosen by code (no ambiguity for ChatGPT).
- Per text, omissions never exceed `omission_budget(n)` (coverage stays ≥ 0.9). `coverage_below_threshold` gets its own text, with no other omission, preferably on a small base, and removes `budget + 1` items.
- The section of every injected error is balanced across the four sections within a text.
- If the catalog cannot be placed (for example, bases too small), `plan` stops and says which type does not fit.

## 5. Validation gate (step 7)

Run on every reply; any problem becomes a line in the fix prompt.

1. **Manifest**: `guide_id`/`base_id`, and `error_id`, `error_type`, `severity`, `section` equal to the plan; `excerpt` null exactly for omissions.
2. **No unexplained diff**: sentence-level diff against the golden text. Every changed or deleted unit must be explained by an injected excerpt (overlap), by the removal of an omission target's tag, or by a detail omission in its section.
3. **Per error**: the excerpt is copied exactly, is new (except `redundancy_repetition`), `entity` is real and tagged or untagged as required, targets are no longer mentioned (also after `normalize_tags`, which re-tags bare names), and the catalog `post_conditions` hold.
4. **Code oracle**: after `normalize_tags`, `check_explanation` must report **exactly** the code errors that were asked for (matched by check, section and entity/excerpt) and **no other**. This catches an invented name repaired as a near miss, a number that already exists in the facts, too many omissions (coverage), and any accidental number or name change.

It cannot check meaning (is the "inverted" direction really wrong?). Skim the final `judge_dataset.json` once (excerpt + message per error, about an hour).

### Dataset format

`golden_bases.json`: `[{base_id, size, facts, sections, draft_errors, changes}]`, where `changes` is the list **after the manual review** (section 2): `{section, before, after, reason}` per accepted or modified edit, with no entry for rejected ones.
`judge_dataset.json`: `[{case_id, base_id, size, sections, errors: [{error_id, error_type, severity, check, accepted_checks, detector, section, excerpt, message, entity, targets, diff_hunk}]}]`, where `severity/check/section/excerpt/message` are the fields of `ExplanationError`.

## 6. Running the evaluation (`evaluations/judge_eval/run_eval/`)

Commands (set `GEMINI_API_KEY` / `GROQ_API_KEY` or use the keys saved in the app):

- `python -m evaluations.judge_eval.run_eval run --model gemini/gemini-flash-lite-latest --runs 3`: calls the judge. Repeat `--model` for several judges.
- `... status`: calls ok and failed per judge, with the reason of each failure.
- `... report`: writes `work/judge_eval/report.md` from the calls already made.

For each perturbed text and golden base: `normalize_tags` → `complete_sections` → `check_explanation` (**`code_errors`**) → `judge_messages(facts, render_text(..., include_limitations=False))` → `ask_model(..., schema=JudgeReport)` → `errors_from_judge` (**`judge_errors`**). The report compares `code_errors` alone with `code_errors + judge_errors`.

- **Reuse**: every judge call is stored in `work/judge_eval/judge_runs.jsonl`, with key `(model, case_id, run)`, its status (and the error text if it failed) and its duration. `run` only makes the calls that are not yet ok, so it can be stopped, repeated, or given more judges or runs. `check_explanation` is deterministic and runs once per text.
- **Retries** (rate limits, invalid output) belong to `ask_model`. The evaluation does not retry. A failed call stays in the file and is repeated by the next `run`.
- **Runs**: R = 3-4 per case at the production temperature. An error's score is the share of its runs that found it.
- **Timeout**: generous (120 s by default), so a slow answer is not a miss. Time per run = `check_explanation` + the judge call.
- **Matching** (one-to-one): `pred.section == expected.section`; `pred.check in accepted_checks`; if both have an excerpt, they overlap (tag-normalized; compared with `excerpt` and `diff_hunk`); for omissions, the entity name appears in `pred.message`.
- **Three views of a hit**: *strict* (same severity), *same class* (critical/serious vs minor agrees) and *any severity*.
- **False positive**: a finding that matches no planted error. On a golden base that is any finding; on a perturbed text it can also be a real problem of the base.

### Report

One `report.md`, with no statistics beyond percentages and counts:

1. **Overview**: code alone vs code + each judge. Strict / same class / any severity, overall and for critical, serious and minor; time per run; failed calls by reason. Below it, false positives on golden and on perturbed texts.
2. **Per judge**: severity confusion matrix (planted vs reported), results by group of errors and by type of error (same columns as the overview).

All error types are included, probes too. Compare the critical / serious / minor numbers with the targets of `modulo-explicacion.md` (90 / 80 / 60 %) by eye: there are no confidence intervals, and some types have only a few errors.

## 7. Not covered here

Groundedness/consistency/completeness ≥ 80 % (needs N ≥ 10 explanations and the claim-extraction judge), correction-limit overruns < 15 % and mean time < 60 s are separate criteria. `corrections_used` and wall time of the golden generation are cheap by-products, but with a few curated bases they are not a representative sample.
