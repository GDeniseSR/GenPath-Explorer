"""The report: the code alone against the code + each judge, as one markdown text.

Each planted error is looked for in the findings of the code alone and of code + judge (one-to-one matching).
It counts as found with *any* severity, with the *same* severity (strict), or in the *same class*: blocking
(critical/serious) vs minor. With several runs, an error's score is the share of runs that found it.
A false positive is a finding that matches no planted error (so on golden texts, any finding).
Probe errors are included like any other.
"""

import statistics
from collections import Counter, defaultdict
from collections.abc import Iterable
from dataclasses import dataclass, field

from evaluations.judge_eval.build_dataset.models import DatasetError
from evaluations.judge_eval.run_eval.cases import EvalCase, Prepared, prepare
from evaluations.judge_eval.run_eval.groups import GROUP_OF
from evaluations.judge_eval.run_eval.judge_run import JudgeRecord
from evaluations.judge_eval.run_eval.matching import BLOCKING, hit_views, match_errors, mentions
from src.api.models.explanation_models import ExplanationError

Hit = tuple[int, int, int]  # any, strict, same class


@dataclass
class Result:
    """What one verifier (code alone, or code + one judge) did over the texts it has runs for."""

    errors: dict[tuple[str, str], tuple[DatasetError, list[Hit]]] = field(default_factory=dict)  # (case, error) -> hits per run
    golden_fps: list[list[ExplanationError]] = field(default_factory=list)  # false positives per run
    perturbed_fps: list[list[ExplanationError]] = field(default_factory=list)
    seconds: list[float] = field(default_factory=list)  # time per run (code + judge)
    confusion: Counter = field(default_factory=Counter)  # (planted severity, reported severity or 'missed') per run
    texts: tuple[int, int] = (0, 0)  # perturbed and golden texts with at least one run


def coverage_omissions(expected: list[DatasetError], code_errors: list[ExplanationError]) -> set[int]:
    """Code omissions that a coverage_below_threshold error asked for: not false positives."""

    names = [t.name for e in expected if e.section is None and e.check == "omission" for t in e.targets]
    return {i for i, c in enumerate(code_errors) if c.check == "omission" and any(mentions(n, c.message) for n in names)}


def analyse(cases: list[EvalCase], prepared: dict[str, Prepared], runs: dict[str, list[tuple[list[ExplanationError], float]]]) -> Result:
    """runs: case_id -> [(judge findings, judge seconds)] of its completed runs (no findings for the code alone)."""

    result = Result()
    perturbed = golden = 0
    for case in cases:
        prep, case_runs = prepared[case.case_id], runs.get(case.case_id, [])
        if not case_runs:
            continue
        expected = list(case.errors)
        perturbed += case.kind == "perturbed"
        golden += case.kind == "golden"
        explained = coverage_omissions(expected, prep.code_errors)
        for judge_errors, judge_seconds in case_runs:
            predicted = [*prep.code_errors, *judge_errors]
            matching = match_errors(prep.sections, expected, predicted)
            for i, error in enumerate(expected):
                pair = matching.predicted_for(i)
                pred = predicted[pair] if pair is not None else None
                hit = hit_views(error, pred)
                result.confusion[(error.severity, pred.severity if pred else "missed")] += 1
                result.errors.setdefault((case.case_id, error.error_id), (error, []))[1].append(hit)
            false_positives = [predicted[j] for j in matching.extra if j not in explained]
            (result.golden_fps if case.kind == "golden" else result.perturbed_fps).append(false_positives)
            result.seconds.append(prep.code_seconds + judge_seconds)
    result.texts = (perturbed, golden)
    return result


# ------------------------------------------------------------------ numbers


SEVERITIES = ("critical", "serious", "minor")


def rates(items: Iterable[tuple[DatasetError, list[Hit]]]) -> tuple[int, list[float | None]]:
    """(number of errors, [strict, same class, any]): mean over errors of the share of runs that found each."""

    items = [hits for _, hits in items if hits]
    if not items:
        return 0, [None, None, None]
    return len(items), [statistics.fmean(statistics.fmean(h[k] for h in hits) for hits in items) for k in (1, 2, 0)]


def triple(items: list[tuple[DatasetError, list[Hit]]]) -> str:
    n, values = rates(items)
    shown = [f"{100 * v:.0f}" for v in values if v is not None]
    return "–" if not n else shown[0] if len(set(shown)) == 1 else " / ".join(shown)


def severity_cells(items: list[tuple[DatasetError, list[Hit]]]) -> list[str]:
    """All, Critical, Serious, Minor: each 'strict / same class / any'."""

    return [triple(items), *(triple([i for i in items if i[0].severity == s]) for s in SEVERITIES)]


SEVERITY_HEADER = ["All", "Critical", "Serious", "Minor"]


def pct(value: float | None) -> str:
    return "–" if value is None else f"{100 * value:.0f} %"


def duration(seconds: float) -> str:
    return f"{seconds * 1000:.0f} ms" if seconds < 1 else f"{seconds:.1f} s"


def p95(values: list[float]) -> float:
    return sorted(values)[min(len(values) - 1, int(0.95 * len(values)))]


def fp_cells(false_positives: list[list[ExplanationError]]) -> list[str]:
    """Texts-runs with a false positive, with a blocking one, and false positives per text-run."""

    n = len(false_positives)
    if not n:
        return ["–", "–", "–"]
    return [
        pct(sum(bool(f) for f in false_positives) / n),
        pct(sum(any(x.severity in BLOCKING for x in f) for f in false_positives) / n),
        f"{sum(map(len, false_positives)) / n:.2f}",
    ]


def table(header: list[str], rows: list[list[str]]) -> str:
    lines = ["| " + " | ".join(header) + " |", "|" + "---|" * len(header)]
    return "\n".join(lines + ["| " + " | ".join(row) + " |" for row in rows])


# ------------------------------------------------------------------ the report


def build_report(cases: list[EvalCase], records: Iterable[JudgeRecord], only_models: list[str] | None = None) -> str:
    prepared = {c.case_id: prepare(c) for c in cases}
    perturbed_total = sum(c.kind == "perturbed" for c in cases)
    golden_total = len(cases) - perturbed_total
    known = {c.case_id for c in cases}

    by_model: dict[str, dict[str, list[tuple[list[ExplanationError], float]]]] = defaultdict(lambda: defaultdict(list))
    failed: dict[str, Counter] = defaultdict(Counter)  # model -> reason -> calls that are still failed
    for r in sorted(records, key=lambda r: (r.model, r.case_id, r.run)):
        if r.case_id in known and (not only_models or r.model in only_models):
            if r.ok:
                by_model[r.model][r.case_id].append((r.judge_errors, r.seconds))
            else:
                failed[r.model][r.status] += 1

    code = analyse(cases, prepared, {c.case_id: [([], 0.0)] for c in cases})
    results = {model: analyse(cases, prepared, runs) for model, runs in sorted(by_model.items())}
    failures = {m: ", ".join(f"{why} {n}" for why, n in failed[m].most_common()) or "–" for m in results}

    def row(label: str, res: Result, with_texts: bool) -> list[str]:
        model = label.removeprefix("Code + ")
        texts = f"{res.texts[0]}/{perturbed_total} + {res.texts[1]}/{golden_total}" if with_texts else f"{perturbed_total} + {golden_total}"
        return [
            label, texts, str(rates(res.errors.values())[0]),
            *severity_cells(list(res.errors.values())),
            duration(statistics.fmean(res.seconds)), duration(p95(res.seconds)),
            failures.get(model, "–") if with_texts else "–",
        ]

    verifiers = [("Code alone", code), *((f"Code + {m}", r) for m, r in results.items())]
    out = [
        "# Judge evaluation report",
        "",
        f"{perturbed_total} perturbed texts ({sum(len(c.errors) for c in cases)} planted errors) and {golden_total} golden texts. "
        "Only completed judge calls count. With several runs, an error's score is the share of runs that found it.",
        "",
        "Every cell is **strict / same class / any severity**, in %. A single number means the three are equal:",
        "",
        "- **Strict**: reported with the same severity as the planted one.",
        "- **Same class**: reported as blocking (critical/serious) when it is critical/serious, and as minor when it is minor.",
        "- **Any severity**: reported, whatever its severity.",
        "",
        "Code alone is measured on all texts; a judge with unfinished calls is measured only on the texts it completed (see *Errors*), and its own "
        "section shows code alone on those same errors.",
        "",
        "## Overview",
        "",
        table(
            ["Verifier", "Texts (perturbed + golden)", "Errors", *SEVERITY_HEADER, "Time/run mean", "Time/run p95", "Failed calls"],
            [row(label, res, label != "Code alone") for label, res in verifiers],
        ),
        "",
        "### False positives",
        "",
        "Findings that match no planted error (on a golden text, any finding). On perturbed texts this can include "
        "real problems that the base text already had.",
        "",
        table(
            ["Verifier", "Golden: runs with FP", "blocking FP", "FP/run", "Perturbed: runs with FP", "blocking FP", "FP/run"],
            [[label, *fp_cells(res.golden_fps), *fp_cells(res.perturbed_fps)] for label, res in verifiers],
        ),
    ]

    for model, res in results.items():
        groups: dict[str, list] = defaultdict(list)
        types: dict[str, list] = defaultdict(list)
        for key, item in res.errors.items():
            groups[GROUP_OF.get(item[0].error_type, "Other")].append((key, item))
            types[item[0].error_type].append((key, item))

        def rows(buckets: dict[str, list], extra) -> list[list[str]]:
            lines = []
            for name, bucket in sorted(buckets.items()):
                code_items = [code.errors[key] for key, _ in bucket]
                items = [item for _, item in bucket]
                lines.append([name, *extra(items), str(len(items)), triple(code_items), *severity_cells(items)])
            return lines

        header = ["n", "Code alone", "Code + judge (all)", "Critical", "Serious", "Minor"]
        matrix = [[sev, *(str(res.confusion[(sev, rep)]) for rep in (*SEVERITIES, "missed"))] for sev in SEVERITIES]
        out += [
            "", f"## {model}", "",
            f"Texts with completed runs: {res.texts[0]}/{perturbed_total} perturbed, {res.texts[1]}/{golden_total} golden. "
            "Columns after *Code alone* are code + judge.",
            "", "### Severity confusion matrix", "",
            "Planted severity (rows) against the severity reported for it (columns), in error-runs.", "",
            table(["Planted \\ reported", *SEVERITIES, "missed"], matrix),
            "", "### By group of errors", "",
            table(["Group", *header], rows(groups, lambda i: [])),
            "", "### By type of error", "",
            table(["Type", "Severity", *header], rows(types, lambda i: [i[0][0].severity])),
        ]
    return "\n".join(out) + "\n"
