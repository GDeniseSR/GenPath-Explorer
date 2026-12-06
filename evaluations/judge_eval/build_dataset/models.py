"""Typed models of the dataset builder: configs, the plan, ChatGPT replies and the final dataset."""

from typing import Any, Literal, Self, cast, get_args

from pydantic import BaseModel, ConfigDict, Field, model_validator

from src.api.models.explanation_models import (
    ErrorCheck,
    ErrorSeverity,
    ExplanationError,
    ExplanationSettings,
)
from src.explanation.facts import Facts
from src.explanation.sections import Section

SECTIONS: tuple[Section, ...] = get_args(Section)
MIN_ERRORS_PER_SEVERITY = 20  # Acceptance criterion of the module spec.

SizeClass = Literal["small", "medium", "big", "edge_cases"]
# Who is expected to find the error. "probe" is a documented limitation of the current design.
Detector = Literal["code", "judge", "probe"]
# inject: the text is changed (excerpt). omit_entity: a pathway or gene disappears (code omission).
# omit_coverage: enough items disappear to go below MIN_COVERAGE. omit_detail: a detail disappears
# but its tag stays (the judge's "completeness").
Mode = Literal["inject", "omit_entity", "omit_coverage", "omit_detail"]
TargetPool = Literal[
    "pathway_non_specific", "pathway_specific", "gene_top", "gene_secondary", "pathway_mixed_or_opposite"
]
PostCondition = Literal[
    "numbers_changed",
    "direction_words_changed",
    "detail_removed",
    "cell_type_mentions_decreased",
    "excerpt_repeated",
]
EntityKind = Literal["pathway", "gene", "cell_type"]
CODE_CHECKS: frozenset[str] = frozenset(
    {"unknown_gene", "unknown_pathway", "unknown_cell_type", "unknown_number", "omission"}
)


class Strict(BaseModel):
    model_config = ConfigDict(extra="forbid")


class Lenient(BaseModel):
    """For what ChatGPT writes: extra keys are ignored."""

    model_config = ConfigDict(extra="ignore")


def _all_sections(sections: dict[Section, str]) -> dict[Section, str]:
    if set(sections) != set(SECTIONS):
        raise ValueError(f"sections must have exactly the keys {list(SECTIONS)}, got {list(sections)}")
    empty = [name for name, text in sections.items() if not text.strip()]
    if empty:
        raise ValueError(f"empty sections: {empty}")
    return sections


# ------------------------------------------------------------------ configs


class BaseConfig(Strict):
    """One golden explanation to generate: the request form of POST /explanation/{dataset_id}."""

    base_id: str = Field(pattern=r"^[a-z0-9_]+$")
    size: SizeClass
    dataset_id: int
    request: dict[str, Any]  # Body of the request (ComparisonFilters).
    settings: ExplanationSettings | None = None  # Overrides default_settings for this base.
    count: int = Field(1, ge=1)  # How many explanations to generate with this request form.
    notes: str = ""

    def expand(self) -> list["BaseConfig"]:
        """count == 1 keeps the id; otherwise <base_id>_01 ... <base_id>_NN (each one a new generation)."""

        if self.count == 1:
            return [self]
        return [
            self.model_copy(update={"base_id": f"{self.base_id}_{number:02d}", "count": 1})
            for number in range(1, self.count + 1)
        ]


class GenerationConfigs(Strict):
    api_url: str  # Without trailing slash, including any prefix of the router.
    timeout_seconds: float = 300
    cooldown_seconds: float = Field(0, ge=0)  # Wait between two generations (rate limits).
    default_settings: ExplanationSettings
    default_request: dict[str, Any] = {}  # Fields shared by every base; each base's `request` overrides them.
    bases: list[BaseConfig] = Field(min_length=1)

    @model_validator(mode="after")
    def unique_ids(self) -> Self:
        ids = [base.base_id for base in self.expanded()]
        if len(set(ids)) != len(ids):
            raise ValueError("duplicated base_id (after expanding count)")
        return self

    def expanded(self) -> list[BaseConfig]:
        """Every explanation to generate: the bases with count > 1 repeated."""

        return [
            item.model_copy(update={"request": {**self.default_request, **item.request}})
            for base in self.bases
            for item in base.expand()
        ]


class ErrorTypeSpec(Strict):
    """One kind of error: how it is injected and how the verifier is expected to see it."""

    severity: ErrorSeverity
    check: ErrorCheck  # The canonical ExplanationError.check.
    accepted_checks: list[ErrorCheck]
    detector: Detector
    mode: Mode = "inject"
    count: int = Field(ge=0)
    sections: list[Section] = []  # Where it may be injected (inject and omit_detail without pool).
    target_pool: TargetPool | None = None  # What the planner removes (omit_entity, partial omission).
    entity_kind: EntityKind | None = None  # The error invents a name of this kind (reply.entity).
    entity_tagged: bool = False
    post_conditions: list[PostCondition] = []
    instruction: str
    example: str
    note: str = ""

    @model_validator(mode="after")
    def coherent(self) -> Self:
        if self.check not in self.accepted_checks:
            raise ValueError("check must be one of accepted_checks")
        if self.detector == "code" and self.check not in CODE_CHECKS:
            raise ValueError("a code error needs a code check")
        if self.detector != "code" and self.check in CODE_CHECKS:
            raise ValueError("judge and probe errors need a judge check")
        if self.mode == "inject" and not self.sections:
            raise ValueError("inject errors need sections")
        if self.mode in ("omit_entity", "omit_coverage") and self.sections:
            raise ValueError("omissions get their section from the code rule: leave sections empty")
        if self.mode == "omit_entity" and self.target_pool is None:
            raise ValueError("omit_entity needs a target_pool")
        if self.mode == "omit_detail" and not (self.sections or self.target_pool):
            raise ValueError("omit_detail needs sections or a target_pool")
        if self.entity_kind is not None and self.mode != "inject":
            raise ValueError("only inject errors invent entities")
        return self


class Catalog(Strict):
    per_base: int = Field(ge=1)  # K perturbed texts per golden base.
    seed: int
    golden_min_similarity: float = Field(gt=0, le=1)  # Minimum similarity of a corrected golden section.
    error_types: dict[str, ErrorTypeSpec]

    @model_validator(mode="after")
    def enough_errors(self) -> Self:
        for severity, total in self.totals_by_severity().items():
            if total < MIN_ERRORS_PER_SEVERITY:
                raise ValueError(f"only {total} {severity} errors: at least {MIN_ERRORS_PER_SEVERITY} needed")
        return self

    def totals_by_severity(self) -> dict[ErrorSeverity, int]:
        totals: dict[ErrorSeverity, int] = {"critical": 0, "serious": 0, "minor": 0}
        for spec in self.error_types.values():
            totals[spec.severity] += spec.count
        return totals

    @property
    def total_errors(self) -> int:
        return sum(spec.count for spec in self.error_types.values())


# ------------------------------------------------------------------ golden


class GoldenDraft(Strict):
    """What the explanation endpoint returned, with the tags of the checks (<pw>ID</pw>)."""

    base_id: str
    size: SizeClass
    facts: dict[str, Any]
    sections: dict[Section, str]
    detected_errors: list[ExplanationError]
    generator: str
    judge: str | None
    corrections_used: int
    verified: bool
    ran_out_of_time: bool


class ChangeNote(Lenient):
    section: str = ""
    before: str = ""
    after: str = ""
    reason: str = ""


class GoldenReply(Lenient):
    sections: dict[Section, str]
    changes: list[ChangeNote] = []

    @model_validator(mode="after")
    def complete(self) -> Self:
        _all_sections(self.sections)
        return self


class GoldenBase(Strict):
    base_id: str
    size: SizeClass
    facts: dict[str, Any]
    sections: dict[Section, str]
    draft_errors: int  # How many errors the system left in the text before the manual correction.
    changes: list[ChangeNote] = []

    def typed_facts(self) -> Facts:
        return cast(Facts, self.facts)


# ------------------------------------------------------------------ plan


class TargetRef(Strict):
    kind: Literal["pathway", "gene"]
    name: str


class AssignedError(Strict):
    error_id: str
    error_type: str
    severity: ErrorSeverity
    check: ErrorCheck
    section: Section | None  # None for coverage_below_threshold.
    targets: list[TargetRef] = []


class Guide(Strict):
    guide_id: str
    base_id: str
    golden_sha: str  # Of the golden sections: the plan is stale if the golden text changes.
    errors: list[AssignedError]


class Plan(Strict):
    seed: int
    guides: list[Guide]


# ------------------------------------------------------------------ perturbation reply


class ReplyError(Lenient):
    error_id: str
    error_type: str
    severity: ErrorSeverity
    section: Section | None = None
    excerpt: str | None = None
    message: str = ""
    entity: str | None = None


class PerturbationReply(Lenient):
    guide_id: str
    base_id: str
    sections: dict[Section, str]
    errors: list[ReplyError]

    @model_validator(mode="after")
    def complete(self) -> Self:
        _all_sections(self.sections)
        return self


# ------------------------------------------------------------------ final dataset


class DatasetError(Strict):
    """One expected error, ready to compare with ExplanationError predictions."""

    error_id: str
    error_type: str
    severity: ErrorSeverity
    check: ErrorCheck
    accepted_checks: list[ErrorCheck]
    detector: Detector
    section: Section | None
    excerpt: str | None
    message: str
    entity: str | None
    targets: list[TargetRef]
    diff_hunk: str  # The changed text (or the removed text, for omissions).


class DatasetCase(Strict):
    case_id: str
    base_id: str
    size: SizeClass
    sections: dict[Section, str]
    errors: list[DatasetError]