"""The texts to evaluate, and the deterministic half of the pipeline run on them.

`prepare` repeats what the `check` node and the start of the `judge` node of src/explanation/graph.py do:
normalize_tags -> complete_sections -> check_explanation, and the messages that the judge receives.
"""

from dataclasses import dataclass
from typing import Literal

from langchain_core.messages import BaseMessage

from evaluations.judge_eval.build_dataset.models import DatasetCase, DatasetError, GoldenBase
from evaluations.judge_eval.build_dataset.workspace import Workspace, load_model, read_json
from src.api.models.explanation_models import ExplanationError
from src.explanation.checks import check_explanation
from src.explanation.facts import Facts
from src.explanation.prompts import judge_messages
from src.explanation.sections import Section, complete_sections, render_text
from src.explanation.tags import KnownNames, TagReport, normalize_tags


@dataclass(frozen=True)
class EvalCase:
    case_id: str  # guide_NN for a perturbed text, the base_id for a golden one.
    base_id: str
    kind: Literal["perturbed", "golden"]
    size: str
    facts: Facts
    sections: dict[Section, str]  # As stored in the dataset (tags as <pw>ID</pw>).
    errors: tuple[DatasetError, ...]  # Empty for golden bases.


@dataclass(frozen=True)
class Prepared:
    """What the verifier sees for one case."""

    sections: dict[Section, str]  # Normalized and completed: the text that the checks and the judge use.
    code_errors: list[ExplanationError]
    untagged_unknown_ids: list[str]  # Pathway-shaped names without tags that are not in the facts (TagReport).
    messages: list[BaseMessage]  # The prompt of the judge.


def load_cases(ws: Workspace, golden_only: bool = False) -> list[EvalCase]:
    """The perturbed texts followed by the golden bases. Exits with a clear message if a file is missing."""

    if not ws.golden_bases_path.exists():
        raise SystemExit(f"{ws.golden_bases_path} does not exist: build the golden bases first.")
    golden = [GoldenBase.model_validate(item) for item in read_json(ws.golden_bases_path)]
    by_base = {base.base_id: base for base in golden}

    cases: list[EvalCase] = []
    if not golden_only:
        if not ws.dataset_path.exists():
            raise SystemExit(
                f"{ws.dataset_path} does not exist yet: finish `perturb-ingest` of the dataset builder, "
                "or pass --golden-only to evaluate only the false positives on the golden bases."
            )
        for item in read_json(ws.dataset_path):
            case = DatasetCase.model_validate(item)
            if case.base_id not in by_base:
                raise SystemExit(f"{case.case_id}: its base {case.base_id} is not in {ws.golden_bases_path.name}.")
            cases.append(
                EvalCase(
                    case.case_id, case.base_id, "perturbed", case.size,
                    by_base[case.base_id].typed_facts(), case.sections, tuple(case.errors),
                )
            )

    cases += [
        EvalCase(base.base_id, base.base_id, "golden", base.size, base.typed_facts(), base.sections, ())
        for base in golden
    ]
    ids = [case.case_id for case in cases]
    if len(set(ids)) != len(ids):
        raise SystemExit("Duplicated case ids between the perturbed texts and the golden bases.")
    return cases


def prepare(case: EvalCase) -> Prepared:
    known = KnownNames.from_facts(case.facts)
    report = TagReport()
    written = {name: normalize_tags(known, text, report) for name, text in case.sections.items()}
    sections = complete_sections(case.facts, written)
    text = render_text(case.facts, sections, include_limitations=False)
    return Prepared(
        sections=sections,
        code_errors=check_explanation(case.facts, sections),
        untagged_unknown_ids=list(report.untagged_unknown_ids),
        messages=judge_messages(case.facts, text),
    )
