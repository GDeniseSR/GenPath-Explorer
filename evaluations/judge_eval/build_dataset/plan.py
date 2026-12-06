"""Step 5 (first half): which errors go into which text. Deterministic for a given seed and catalog."""

import math
import random
from collections import Counter
from dataclasses import dataclass, field

from evaluations.judge_eval.build_dataset.models import (
    SECTIONS,
    AssignedError,
    Catalog,
    ErrorTypeSpec,
    GoldenBase,
    Guide,
    Plan,
    TargetPool,
    TargetRef,
)
from evaluations.judge_eval.build_dataset.textutil import sections_sha
from src.api.models.explanation_models import ErrorSeverity
from src.explanation.checks import MIN_COVERAGE, TOP_GENES
from src.explanation.facts import Facts
from src.explanation.sections import Section, describe_section

MODE_PRIORITY = {"omit_coverage": 0, "omit_entity": 1, "omit_detail": 2, "inject": 3}


class PlanError(RuntimeError):
    pass


@dataclass(frozen=True)
class RequiredItem:
    """A pathway or recurring gene that the code requires in the text (see checks._check_omissions)."""

    kind: str  # "pathway" | "gene"
    name: str
    severity: ErrorSeverity
    section: Section  # Where the code reports its omission.
    pool: TargetPool
    pattern: str | None = None

    @property
    def ref(self) -> TargetRef:
        return TargetRef(kind=self.kind, name=self.name)  # type: ignore[arg-type]

    def in_pool(self, pool: TargetPool) -> bool:
        if pool == "pathway_mixed_or_opposite":
            return self.pattern in ("mixed", "opposite")
        return self.pool == pool


def required_items(facts: Facts) -> list[RequiredItem]:
    """Mirror of the rules of checks._check_omissions. tests/test_judge_dataset.py keeps them in sync."""

    items = [
        RequiredItem(
            "pathway",
            p["pathway_id"],
            "minor" if p["pattern"] == "specific" else "serious",
            "similarities" if p["pattern"] == "same" else "differences",
            "pathway_specific" if p["pattern"] == "specific" else "pathway_non_specific",
            p["pattern"],
        )
        for p in facts["pathways"]
    ]
    items += [
        RequiredItem(
            "gene",
            gene["gene"],
            "serious" if position < TOP_GENES else "minor",
            "common_genes",
            "gene_top" if position < TOP_GENES else "gene_secondary",
        )
        for position, gene in enumerate(facts["recurring_genes"])
    ]
    return items


def omission_budget(total_items: int) -> int:
    """How many items can disappear while coverage stays at MIN_COVERAGE or more."""

    budget = 0
    while total_items and (total_items - budget - 1) / total_items >= MIN_COVERAGE:
        budget += 1
    return budget


@dataclass
class _GuideState:
    number: int
    golden: GoldenBase
    items: list[RequiredItem]
    errors: list[AssignedError] = field(default_factory=list)
    types: Counter[str] = field(default_factory=Counter)
    section_load: Counter[str] = field(default_factory=Counter)
    used: set[tuple[str, str]] = field(default_factory=set)
    omitted: int = 0
    has_coverage: bool = False
    usable: frozenset[str] = frozenset(SECTIONS)  # Sections that have data (no genes: no common_genes).

    @property
    def budget(self) -> int:
        return omission_budget(len(self.items))

    def free_targets(self, pool: TargetPool) -> list[RequiredItem]:
        return [i for i in self.items if i.in_pool(pool) and (i.kind, i.name) not in self.used]

    def can_host(self, spec: ErrorTypeSpec, capacity: int) -> bool:
        if len(self.errors) >= capacity:
            return False
        match spec.mode:
            case "omit_coverage":
                return not self.has_coverage and self.omitted == 0 and len(self.items) > self.budget
            case "omit_entity":
                return (
                    not self.has_coverage
                    and self.omitted < self.budget
                    and bool(self.free_targets(spec.target_pool))  # type: ignore[arg-type]
                )
            case "omit_detail" if spec.target_pool:
                return bool(self.free_targets(spec.target_pool))
            case _:
                return any(name in self.usable for name in spec.sections)


def _coverage_targets(state: _GuideState, rng: random.Random) -> list[RequiredItem]:
    """budget + 1 items: the cheapest ones first (specific pathways, secondary genes)."""

    order = ["pathway_specific", "gene_secondary", "pathway_non_specific", "gene_top"]
    chosen: list[RequiredItem] = []
    for pool in order:
        candidates = state.free_targets(pool)  # type: ignore[arg-type]
        rng.shuffle(candidates)
        chosen += candidates[: state.budget + 1 - len(chosen)]
    return chosen


def _host(state: _GuideState, error_type: str, spec: ErrorTypeSpec, rng: random.Random) -> None:
    section: Section | None
    targets: list[RequiredItem] = []

    if spec.mode == "omit_coverage":
        targets, section = _coverage_targets(state, rng), None
        state.has_coverage = True
        state.omitted += len(targets)
    elif spec.mode == "omit_entity" or (spec.mode == "omit_detail" and spec.target_pool):
        targets = [rng.choice(state.free_targets(spec.target_pool))]  # type: ignore[arg-type]
        section = targets[0].section
        state.omitted += spec.mode == "omit_entity"
    else:
        allowed = sorted((n for n in spec.sections if n in state.usable), key=lambda name: (state.section_load[name], rng.random()))
        section = allowed[0]

    if section:
        state.section_load[section] += 1
    state.used |= {(t.kind, t.name) for t in targets}
    state.types[error_type] += 1
    state.errors.append(
        AssignedError(
            error_id="",  # Numbered at the end.
            error_type=error_type,
            severity=spec.severity,
            check=spec.check,
            section=section,
            targets=[t.ref for t in targets],
        )
    )


def build_plan(catalog: Catalog, bases: list[GoldenBase]) -> Plan:
    rng = random.Random(catalog.seed)
    states = [
        _GuideState(
            number,
            base,
            required_items(base.typed_facts()),
            usable=frozenset(n for n in SECTIONS if describe_section(base.typed_facts(), n)),
        )
        for number, base in enumerate(
            (b for b in sorted(bases, key=lambda b: b.base_id) for _ in range(catalog.per_base)), start=1
        )
    ]
    capacity = math.ceil(catalog.total_errors / len(states))

    instances = sorted(
        ((name, spec) for name, spec in catalog.error_types.items() for _ in range(spec.count)),
        key=lambda pair: MODE_PRIORITY[pair[1].mode],
    )
    for error_type, spec in instances:
        candidates = [state for state in states if state.can_host(spec, capacity)]
        if not candidates:
            raise PlanError(
                f"No text can host '{error_type}' (check the sizes of the bases: omissions need "
                f"at least 10 required items, and the pools must not be empty)."
            )
        noise = {state.number: rng.random() for state in candidates}
        coverage_in_base = Counter(s.golden.base_id for s in states if s.has_coverage)
        if spec.mode == "omit_coverage":  # Small bases first, one per base.
            def key(s: _GuideState) -> tuple:
                return (coverage_in_base[s.golden.base_id], len(s.items), len(s.errors), noise[s.number])
        else:
            def key(s: _GuideState) -> tuple:
                return (len(s.errors), s.types[error_type], noise[s.number])
        _host(min(candidates, key=key), error_type, spec, rng)

    guides = []
    for state in states:
        ordered = sorted(
            state.errors,
            key=lambda e: (SECTIONS.index(e.section) if e.section else len(SECTIONS), e.error_type),
        )
        errors = [
            error.model_copy(update={"error_id": f"err_{state.number:02d}_{index}"})
            for index, error in enumerate(ordered, start=1)
        ]
        guides.append(
            Guide(
                guide_id=f"guide_{state.number:02d}",
                base_id=state.golden.base_id,
                golden_sha=sections_sha(state.golden.sections),
                errors=errors,
            )
        )
    return Plan(seed=catalog.seed, guides=guides)