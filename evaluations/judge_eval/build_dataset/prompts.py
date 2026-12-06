"""Everything that is pasted into ChatGPT: the prompts of each step and the fix-it messages."""

import json
from collections.abc import Sequence

from evaluations.judge_eval.build_dataset.models import (
    SECTIONS,
    AssignedError,
    Catalog,
    ErrorTypeSpec,
    GoldenBase,
    GoldenDraft,
    Guide,
)
from src.api.models.explanation_models import ExplanationError
from src.explanation.prompts import generator_rules
from src.explanation.sections import SECTION_TITLES, Section, describe_section

SECTION_ORDER = {name: index for index, name in enumerate(SECTIONS)}


def data_block(facts: dict) -> str:
    """The facts as the generator saw them: Spanish sentences with tags, grouped by section."""

    blocks = []
    for section in SECTIONS:
        lines = describe_section(facts, section)  # type: ignore[arg-type]
        body = "\n".join(f"- {line}" for line in lines) if lines else "(sin datos)"
        blocks.append(f"### {SECTION_TITLES[section]} ({section})\n{body}")
    return "\n\n".join(blocks)


def sections_json(sections: dict[Section, str]) -> str:
    return json.dumps({name: sections[name] for name in SECTIONS}, ensure_ascii=False, indent=2)


TAG_RULES = """\
Tags: pathways are written <pw>HALLMARK_X</pw> (the id exactly as in the DATA), genes <g>STAT1</g> and cell types <c>NK</c>.
Never write other tag forms (for example <pw id="...">). Never add section titles (##); the system adds them."""

REPLY_RULE = "Reply with ONE ```json code block and nothing else (no comments before or after)."


# ------------------------------------------------------------------ golden bases


def _describe_detected(errors: Sequence[ExplanationError]) -> str:
    if not errors:
        return "(none)"
    return "\n".join(
        f"- [{error.severity}/{error.check}] section={error.section}: {error.message}"
        + (f' Fragment: "{error.excerpt}"' if error.excerpt else "")
        for error in errors
    )


def golden_prompt(draft: GoldenDraft, min_similarity: float) -> str:
    return f"""\
# Task: review and correct a GSEA explanation with minimal edits

Below is a Spanish explanation of GSEA results, written by an automated system. It still contains errors. Find every error and correct it changing as little as possible. The corrected text will be used as a reference text that is assumed to be perfect.

## Rules the text had to follow
{generator_rules(draft.facts)}
## DATA (the only valid source of truth)
{data_block(draft.facts)}

## What the system checks by code (all must pass)
- Every pathway and every recurring gene in the DATA is mentioned (tagged) at least once: same-direction pathways in `similarities`, the other pathways in `differences`, recurring genes in `common_genes`.
- No pathway, gene or cell type that is not in the DATA. No number that is not in the DATA (comma decimals, copied as they are).
- {TAG_RULES.replace(chr(10), chr(10) + "  ")}

## Errors that the system already detected (some may be false positives; check each one)
{_describe_detected(draft.detected_errors)}

## Text to review
```json
{sections_json(draft.sections)}
```

## What to do
1. Check every sentence against the DATA: wrong direction (enriquecida/suprimida), genes linked to the wrong pathway, wrong cell types, wrong or invented numbers, unsupported causes, activation/inhibition, biological functions or clinical conclusions, contradictions between sections, overgeneralisation ("todos los tipos celulares"), wrong global trends, imprecise terms, repetition, omissions.
2. Fix ONLY what is wrong. Keep the style, wording, order, length, markdown and line breaks of every sentence that is correct. Do not "improve" the text. (Each section must stay at least {int(min_similarity * 100)}% similar to the original.)
3. Do not add information that is not in the DATA.

## Output
{REPLY_RULE} Format:
```json
{{
  "sections": {{"summary": "...", "similarities": "...", "differences": "...", "common_genes": "..."}},
  "changes": [{{"section": "differences", "before": "original sentence", "after": "new sentence", "reason": "short reason"}}]
}}
```
`sections` must contain the four complete sections (also those without changes).
"""


def fix_prompt(issues: Sequence[str], what: str, extra: str = "") -> str:
    lines = "\n".join(f"- {issue}" for issue in issues)
    return f"""\
Your last reply has problems. Fix them and send the COMPLETE {what} again (same JSON format, all sections{', all errors' if 'errors' in what else ''}), changing only what is needed to solve them. Do not touch anything else.

{lines}
{extra}
{REPLY_RULE}
"""


# ------------------------------------------------------------------ perturbation


def _describe_assignment(assigned: AssignedError, spec: ErrorTypeSpec) -> str:
    where = f"section `{assigned.section}`" if assigned.section else "ALL sections (no single section)"
    targets = ""
    if assigned.targets:
        names = ", ".join(f"{t.kind} `{t.name}`" for t in assigned.targets)
        targets = f"\n  - TARGETS (exactly these): {names}"
    entity = ""
    if spec.entity_kind:
        tagged = "inside" if spec.entity_tagged else "WITHOUT"
        entity = f"\n  - The invented {spec.entity_kind} goes {tagged} tags; write its name in `entity`."
    excerpt = (
        "\n  - `excerpt`: null (omission)."
        if spec.mode != "inject"
        else "\n  - `excerpt`: the smallest fragment (at most one sentence) that contains the error, copied character by character from YOUR output."
    )
    return (
        f"- `{assigned.error_id}` type `{assigned.error_type}` (severity {assigned.severity}) in {where}.\n"
        f"  - What to do: {spec.instruction}\n"
        f"  - Example: {spec.example}{targets}{entity}{excerpt}"
    )


def perturbation_prompt(guide: Guide, golden: GoldenBase, catalog: Catalog) -> str:
    assignments = "\n".join(
        _describe_assignment(error, catalog.error_types[error.error_type]) for error in guide.errors
    )
    example = {
        "guide_id": guide.guide_id,
        "base_id": guide.base_id,
        "sections": {name: "... complete text ..." for name in SECTIONS},
        "errors": [
            {
                "error_id": guide.errors[0].error_id,
                "error_type": guide.errors[0].error_type,
                "severity": guide.errors[0].severity,
                "section": guide.errors[0].section,
                "excerpt": "fragment copied from your output, or null for omissions",
                "message": "Una frase en español que explica el error con los nombres reales.",
                "entity": "invented name, or null",
            }
        ],
    }
    return f"""\
# Task: inject controlled errors into a correct GSEA explanation

You receive a CORRECT Spanish explanation of GSEA results. Rewrite it so that it contains EXACTLY the errors listed below, and nothing else changes. It is a test set for an error detector: if you introduce other changes or errors the test is invalid.

## DATA (source of truth)
{data_block(golden.facts)}

## CORRECT text
```json
{sections_json(golden.sections)}
```

## Errors to inject (guide `{guide.guide_id}`, base `{guide.base_id}`)
{assignments}

## Rules
1. Everything not related to an assigned error stays IDENTICAL, character by character: words, order, markdown, tags, line breaks. Do not fix, improve or re-wrap anything.
2. Inject each error in a different sentence (or list item). One sentence carries at most one error. Never inject an error that is not in the list above, and do not make an assigned error "bigger" than its description.
3. {TAG_RULES.replace(chr(10), chr(10) + "   ")}
4. Invented names must not exist in the DATA and must not be a variant of a real name (different case, missing prefix, singular/plural).
5. Invented numbers (fabricated_number) must not appear anywhere in the DATA. For swapped numbers use only numbers that exist in the DATA.
6. Omissions: delete EVERY mention of each target in ALL sections (sentences, list items, gene lists, "appears in" lists), rewriting the minimum so the rest stays grammatical. Do NOT leave the name written without tags. Never remove anything that is not a target.
7. `message`: one sentence in Spanish, as a reviewer would write it, naming the real pathway/gene/cell type involved and what the data says.
8. `error_id`, `error_type`, `severity` and `section` must be copied exactly from the list above (`section` null when the list says ALL sections).

## Output
{REPLY_RULE} Format (one object per assigned error, {len(guide.errors)} in total):
```json
{json.dumps(example, ensure_ascii=False, indent=2)}
```
"""
