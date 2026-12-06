"""The report of the evaluation (spec, section 6): numbers in `report.json`, the same in `report.md`.

Everything here is computed from the dataset and the checkpoint, so it can be rerun at any time.
How the numbers are built:
- "any" is the system: code_errors + judge_errors of one run, matched one-to-one with the expected errors.
  "code" and "judge" are the same matching with only the errors of that detector.
- Strict counts a hit only with the expected severity; Blocking needs critical/serious for expected
  critical/serious errors and accepts any severity for minor ones.
- The unit of the recall is the error: each error has a detection rate over the runs that completed, the recall
  is the mean of those rates, and the Wilson interval uses n = number of errors (the repeats of one error
  are not independent, so they are not counted as more evidence).
- Probes (documented limitations) are reported apart and are not in the acceptance set.
"""

import hashlib
import json
import statistics
from collections import Counter
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from evaluations.judge_eval.build_dataset.models import CODE_CHECKS, Catalog, DatasetError
from evaluations.judge_eval.run_eval.cases import EvalCase, Prepared
from evaluations.judge_eval.run_eval.judge_run import JudgeRecord
from evaluations.judge_eval.run_eval.matching import (
    BLOCKING,
    SCORE_LOOSE,
    blocking_hit,
    match_errors,
    mentions,
    plain,
    strict_hit,
    wilson,
)
from src.api.models.explanation_models import ExplanationError
from src.explanation import config

SEVERITIES = ("critical", "serious", "minor")
TARGETS = {"critical": 0.90, "serious": 0.80, "minor": 0.60}  # modulo-explicacion.md
JUDGE_CHECKS = frozenset({"groundedness", "consistency", "completeness"})
SPEC_TIMEOUT_SECONDS = 20  # The number written in the spec. The code says config.JUDGE_TIMEOUT_SECONDS.
FEW = 5  # Up to this many errors of a type, the rate is only qualitative.
VERDICTS = ("real_error", "false_positive")


# ------------------------------------------------------------------ what was observed for each expected error


@dataclass
class RunHit:
    judge: bool  # Found by the judge alone.
    system: bool  # Found by code + judge.
    strict: bool
    blocking: bool
    localized: bool  # The finding that matched points at the error (its excerpt overlaps).


@dataclass
class Observation:
    case_id: str
    error: DatasetError
    code: bool  # Found by the code checks alone (deterministic).
    tags: bool | None  # Found by TagReport.untagged_unknown_ids (only for untagged unknown pathways).
    runs: dict[int, RunHit] = field(default_factory=dict)


@dataclass
class Extras:
    per_text_run: list[dict[str, int]] = field(default_factory=list)  # {"judge": n, "code": n} for each text and run.
    judge_by_severity: Counter = field(default_factory=Counter)
    code_findings: list[str] = field(default_factory=list)


def _is_untagged_pathway(catalog: Catalog, error: DatasetError) -> bool:
    spec = catalog.error_types.get(error.error_type)
    return bool(spec and spec.mode == "inject" and spec.entity_kind == "pathway" and not spec.entity_tagged)


def observe(
    cases: list[EvalCase],
    prepared: dict[str, Prepared],
    runs_of: dict[str, dict[int, JudgeRecord]],
    catalog: Catalog,
) -> tuple[list[Observation], Extras]:
    observations: list[Observation] = []
    extras = Extras()

    for case in (c for c in cases if c.kind == "perturbed"):
        prep, expected = prepared[case.case_id], list(case.errors)
        code_matching = match_errors(prep.sections, expected, prep.code_errors)
        explained_by_coverage = _coverage_explained(expected, prep.code_errors)
        observed = [
            Observation(
                case.case_id,
                error,
                code=index in code_matching.pairs,
                tags=(error.entity in prep.untagged_unknown_ids) if _is_untagged_pathway(catalog, error) else None,
            )
            for index, error in enumerate(expected)
        ]

        for run, record in sorted(runs_of.get(case.case_id, {}).items()):
            combined = [*prep.code_errors, *record.judge_errors]
            judge_matching = match_errors(prep.sections, expected, record.judge_errors)
            system = match_errors(prep.sections, expected, combined)

            for index, error in enumerate(expected):
                pair = system.predicted_for(index)
                predicted = combined[pair] if pair is not None else None
                observed[index].runs[run] = RunHit(
                    judge=index in judge_matching.pairs,
                    system=pair is not None,
                    strict=predicted is not None and strict_hit(error, predicted),
                    blocking=predicted is not None and blocking_hit(error, predicted),
                    localized=pair is not None and system.scores[index] > SCORE_LOOSE,
                )

            left = [j for j in system.extra if not (j < len(prep.code_errors) and j in explained_by_coverage)]
            from_judge = [combined[j] for j in left if j >= len(prep.code_errors)]
            from_code = [combined[j] for j in left if j < len(prep.code_errors)]
            extras.per_text_run.append({"judge": len(from_judge), "code": len(from_code)})
            extras.judge_by_severity.update(error.severity for error in from_judge)
            if run == min(runs_of[case.case_id]):
                extras.code_findings += [f"{case.case_id}: [{e.check}] {e.message}" for e in from_code]

        observations += observed

    return observations, extras


def _coverage_explained(expected: list[DatasetError], code_errors: list[ExplanationError]) -> set[int]:
    """Indexes of the code omissions of items that a coverage error removed on purpose.
    The code reports each missing item and the coverage as separate errors; the dataset has only the coverage one."""

    targets = [t.name for error in expected if error.section is None and error.check == "omission" for t in error.targets]
    return {
        index
        for index, error in enumerate(code_errors)
        if error.check == "omission" and any(mentions(name, error.message) for name in targets)
    }


# ------------------------------------------------------------------ recall


def _rate(observation: Observation, view: str) -> float | None:
    """The share of the completed runs where this error was found. None if no run completed."""

    if not observation.runs:
        return None
    return statistics.fmean(getattr(hit, view) for hit in observation.runs.values())


def recall_cell(observations: list[Observation], view: str, target: float | None) -> dict[str, Any]:
    rates = [rate for o in observations if (rate := _rate(o, view)) is not None]
    cell: dict[str, Any] = {"n": len(observations), "with_runs": len(rates), "mean": None, "ci": None}
    if not rates:
        return cell

    mean = statistics.fmean(rates)
    run_numbers = sorted({run for o in observations for run in o.runs})
    per_run = [
        statistics.fmean(getattr(o.runs[run], view) for o in observations if run in o.runs) for run in run_numbers
    ]
    histogram = Counter(
        f"{sum(getattr(h, view) for h in o.runs.values())}/{len(o.runs)}" for o in observations if o.runs
    )
    cell.update(
        mean=mean,
        ci=wilson(mean * len(rates), len(rates)),
        per_run_mean=statistics.fmean(per_run),
        per_run_sd=statistics.stdev(per_run) if len(per_run) > 1 else None,
        found_in=dict(sorted(histogram.items())),
        target=target,
        meets=None if target is None else mean >= target,
    )
    return cell


def recall_tables(observations: list[Observation]) -> dict[str, Any]:
    def is_probe(o: Observation) -> bool:
        return o.error.detector == "probe"

    tables: dict[str, Any] = {}
    for name, subset in (
        ("acceptance", [o for o in observations if not is_probe(o)]),
        ("probes", [o for o in observations if is_probe(o)]),
    ):
        tables[name] = {
            severity: {
                view: recall_cell(
                    [o for o in subset if o.error.severity == severity],
                    view,
                    TARGETS[severity] if name == "acceptance" else None,
                )
                for view in ("strict", "blocking")
            }
            for severity in SEVERITIES
        }
    return tables


def type_matrix(observations: list[Observation], catalog: Catalog) -> list[dict[str, Any]]:
    rows = []
    for error_type, spec in catalog.error_types.items():
        group = [o for o in observations if o.error.error_type == error_type]
        if not group:
            continue

        def mean_of(values: list[float | None]) -> float | None:
            kept = [v for v in values if v is not None]
            return statistics.fmean(kept) if kept else None

        accepted = set(spec.accepted_checks)
        rows.append(
            {
                "error_type": error_type,
                "severity": spec.severity,
                "detector": spec.detector,
                "n": len(group),
                "code": statistics.fmean(o.code for o in group) if accepted & CODE_CHECKS else None,
                "judge": mean_of([_rate(o, "judge") for o in group]) if accepted & JUDGE_CHECKS else None,
                "strict": mean_of([_rate(o, "strict") for o in group]),
                "blocking": mean_of([_rate(o, "blocking") for o in group]),
                "tags": statistics.fmean(bool(o.tags) for o in group) if group[0].tags is not None else None,
            }
        )
    return rows


# ------------------------------------------------------------------ golden bases: false positives and adjudication


def finding_key(case_id: str, error: ExplanationError) -> str:
    """The same finding in other runs (or other models) has the same key: what it quotes, or what it says."""

    basis = f"{error.section}|{plain(error.excerpt)}" if error.excerpt else f"{error.check}|{plain(error.message)}"
    return f"{case_id}:{hashlib.sha1(basis.encode()).hexdigest()[:10]}"


def load_adjudication(path: Path) -> dict[str, dict[str, Any]]:
    if not path.exists():
        return {}
    return json.loads(path.read_text(encoding="utf-8")).get("findings", {})


def merge_adjudication(
    existing: dict[str, dict[str, Any]], records: list[JudgeRecord], golden_ids: set[str]
) -> dict[str, dict[str, Any]]:
    """The findings of the judge on golden bases, one entry each, with the verdicts that were already written."""

    merged = {key: dict(entry) for key, entry in existing.items()}
    for record in sorted((r for r in records if r.ok and r.case_id in golden_ids), key=lambda r: (r.case_id, r.run)):
        for error in record.judge_errors:
            key = finding_key(record.case_id, error)
            entry = merged.setdefault(
                key,
                {
                    "case_id": record.case_id,
                    "section": error.section,
                    "check": error.check,
                    "severity": error.severity,
                    "excerpt": error.excerpt,
                    "message": error.message,
                    "verdict": None,  # Fill in: "real_error" or "false_positive".
                    "note": "",
                },
            )
            seen = entry.setdefault("seen_in", [])
            if f"{record.model}#{record.run}" not in seen:
                seen.append(f"{record.model}#{record.run}")
    return merged


def write_adjudication(path: Path, findings: dict[str, dict[str, Any]]) -> None:
    text = json.dumps(
        {
            "instructions": 'Set "verdict" of each finding to "real_error" (the golden text really has this problem) '
            'or "false_positive". A finding without verdict counts as a false positive until it is adjudicated.',
            "findings": findings,
        },
        ensure_ascii=False,
        indent=2,
    )
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text + "\n", encoding="utf-8")


def golden_summary(
    cases: list[EvalCase],
    prepared: dict[str, Prepared],
    runs_of: dict[str, dict[int, JudgeRecord]],
    adjudication: dict[str, dict[str, Any]],
) -> dict[str, Any]:
    golden = [c for c in cases if c.kind == "golden"]
    texts_runs = [(case, record) for case in golden for record in runs_of.get(case.case_id, {}).values()]
    if not texts_runs:
        return {"texts": len(golden), "text_runs": 0}

    def verdict(case: EvalCase, error: ExplanationError) -> str | None:
        return adjudication.get(finding_key(case.case_id, error), {}).get("verdict")

    def false_positives(case: EvalCase, record: JudgeRecord) -> list[ExplanationError]:
        return [e for e in record.judge_errors if verdict(case, e) != "real_error"]

    def share(selected: list[tuple[EvalCase, JudgeRecord]]) -> float:
        return len(selected) / len(texts_runs)

    findings = [(case, e) for case, record in texts_runs for e in record.judge_errors]
    verdicts = Counter(verdict(case, e) or "pending" for case, e in findings)
    unique = {finding_key(case.case_id, e) for case, e in findings}
    return {
        "texts": len(golden),
        "text_runs": len(texts_runs),
        "flagged_raw": share([(c, r) for c, r in texts_runs if r.judge_errors]),
        "blocking_raw": share([(c, r) for c, r in texts_runs if any(e.severity in BLOCKING for e in r.judge_errors)]),
        "flagged": share([(c, r) for c, r in texts_runs if false_positives(c, r)]),
        "blocking": share([(c, r) for c, r in texts_runs if any(e.severity in BLOCKING for e in false_positives(c, r))]),
        "flagged_in_any_run": len({c.case_id for c, r in texts_runs if false_positives(c, r)}),
        "findings": len(findings),
        "unique_findings": len(unique),
        "verdicts": dict(verdicts),
        "adjudicated": not verdicts.get("pending"),
        "code_errors_on_golden": [
            f"{case.case_id}: [{e.check}] {e.message}" for case in golden for e in prepared[case.case_id].code_errors
        ],
        "tag_report_flags": sorted(c.case_id for c in golden if prepared[c.case_id].untagged_unknown_ids),
    }


# ------------------------------------------------------------------ the judge itself


def percentile(values: list[float], fraction: float) -> float:
    ordered = sorted(values)
    return ordered[min(len(ordered) - 1, max(0, round(fraction * len(ordered) + 0.5) - 1))]


def judge_summary(records: list[JudgeRecord], observations: list[Observation]) -> dict[str, Any]:
    ok = [r for r in records if r.ok]
    summary: dict[str, Any] = {
        "calls": len(records),
        "ok": len(ok),
        "failed": dict(Counter(r.status for r in records if not r.ok)),
        "retried_calls": sum(r.attempts > 1 for r in ok),
    }
    if not ok:
        return summary

    quotable = [e for r in ok for e in r.judge_errors if e.check != "completeness"]
    hits = [h for o in observations if o.error.excerpt is not None for h in o.runs.values() if h.judge]
    # last_attempt_seconds is what the production timeout applies to. Without the callback data, the whole call.
    latency = [r.last_attempt_seconds if r.last_attempt_seconds is not None else r.seconds for r in ok]
    summary.update(
        localization_of_findings=(
            sum(e.excerpt is not None for e in quotable) / len(quotable) if quotable else None
        ),
        localization_of_findings_n=len(quotable),
        localization_of_hits=sum(h.localized for h in hits) / len(hits) if hits else None,
        localization_of_hits_n=len(hits),
        latency_seconds={
            "mean": statistics.fmean(latency),
            "p50": percentile(latency, 0.5),
            "p95": percentile(latency, 0.95),
            "max": max(latency),
        },
        share_over_timeout={
            f"{seconds} s": sum(v > seconds for v in latency) / len(latency)
            for seconds in sorted({config.JUDGE_TIMEOUT_SECONDS, SPEC_TIMEOUT_SECONDS})
        },
        tokens={
            "input_mean": statistics.fmean(r.input_tokens for r in ok),
            "output_mean": statistics.fmean(r.output_tokens for r in ok),
            "input_total": sum(r.input_tokens for r in ok),
            "output_total": sum(r.output_tokens for r in ok),
        },
    )
    return summary


def tag_detector_summary(observations: list[Observation], golden: dict[str, Any]) -> dict[str, Any]:
    group = [o for o in observations if o.tags is not None]
    return {
        "n": len(group),
        "found": sum(bool(o.tags) for o in group),
        "false_flags_on_golden": golden.get("tag_report_flags", []),
    }


# ------------------------------------------------------------------ everything


def build_results(
    cases: list[EvalCase],
    prepared: dict[str, Prepared],
    records: list[JudgeRecord],
    catalog: Catalog,
    runs_requested: int,
    adjudication: dict[str, dict[str, Any]],
) -> dict[str, Any]:
    models = sorted({r.model for r in records})
    results: dict[str, Any] = {
        "meta": {
            "models": models,
            "runs_requested": runs_requested,
            "perturbed_texts": sum(c.kind == "perturbed" for c in cases),
            "golden_texts": sum(c.kind == "golden" for c in cases),
            "expected_errors": sum(len(c.errors) for c in cases),
            "production_judge_timeout_seconds": config.JUDGE_TIMEOUT_SECONDS,
        },
        "models": {},
    }

    case_ids = {c.case_id for c in cases}
    for model in models:
        mine = [r for r in records if r.model == model and r.case_id in case_ids]
        runs_of: dict[str, dict[int, JudgeRecord]] = {}
        for record in mine:
            if record.ok:
                runs_of.setdefault(record.case_id, {})[record.run] = record

        observations, extras = observe(cases, prepared, runs_of, catalog)
        golden = golden_summary(cases, prepared, runs_of, adjudication)
        perturbed_runs = len(extras.per_text_run)
        results["models"][model] = {
            "recall": recall_tables(observations),
            "by_type": type_matrix(observations, catalog),
            "extras": {
                "text_runs": perturbed_runs,
                "judge_per_text_run": statistics.fmean(x["judge"] for x in extras.per_text_run) if perturbed_runs else None,
                "judge_by_severity": dict(extras.judge_by_severity),
                "code_findings": extras.code_findings,
            },
            "golden": golden,
            "judge": judge_summary(mine, observations),
            "tag_detector": tag_detector_summary(observations, golden),
        }
    return results


# ------------------------------------------------------------------ markdown


def pct(value: float | None) -> str:
    return "–" if value is None else f"{100 * value:.0f} %"


def _table(headers: list[str], rows: list[list[Any]]) -> str:
    lines = ["| " + " | ".join(headers) + " |", "|" + "|".join("---" for _ in headers) + "|"]
    lines += ["| " + " | ".join(str(cell) for cell in row) + " |" for row in rows]
    return "\n".join(lines)


def _recall_rows(table: dict[str, Any], with_target: bool) -> list[list[Any]]:
    rows = []
    for severity in SEVERITIES:
        for view in ("strict", "blocking"):
            cell = table[severity][view]
            if cell["mean"] is None:
                rows.append([severity, view, cell["n"], "no data", "", "", "", ""] if with_target else [severity, view, cell["n"], "no data", "", "", ""])
                continue
            ci = f"{pct(cell['ci'][0])}–{pct(cell['ci'][1])}"
            sd = "" if cell["per_run_sd"] is None else f" ± {100 * cell['per_run_sd']:.1f}"
            row = [
                severity, view, cell["n"], f"**{pct(cell['mean'])}**", ci,
                f"{100 * cell['per_run_mean']:.1f}{sd} %",
                ", ".join(f"{k}: {v}" for k, v in cell["found_in"].items()),
            ]
            if with_target:
                verdict = "yes" if cell["meets"] else "NO"
                low = "" if cell["ci"][0] >= cell["target"] else " (CI lower bound below)"
                row.append(f"≥ {pct(cell['target'])}: {verdict}{low}")
            rows.append(row)
    return rows


def render_markdown(results: dict[str, Any]) -> str:
    meta = results["meta"]
    out = [
        "# Judge evaluation report",
        "",
        f"{meta['perturbed_texts']} perturbed texts ({meta['expected_errors']} errors) and {meta['golden_texts']} golden bases. "
        f"Runs requested per case: {meta['runs_requested']}. Models: {', '.join(meta['models']) or 'none'}.",
        "",
        "Recall is the mean over errors of the share of completed runs in which the system (code + judge) found the error, "
        "matched one-to-one. The interval is Wilson 95 % with n = number of errors. "
        "Probes are known limitations and are not in the acceptance set.",
    ]

    for model, result in results["models"].items():
        recall_headers = ["severity", "view", "errors", "recall", "Wilson 95 %", "per-run mean ± sd", "found in k/runs"]
        out += ["", f"## {model}", "", "### 1. Recall (acceptance set, probes excluded)", ""]
        out.append(_table(recall_headers + ["target"], _recall_rows(result["recall"]["acceptance"], True)))
        out += ["", "Probes (reported apart):", ""]
        out.append(_table(recall_headers, _recall_rows(result["recall"]["probes"], False)))

        out += ["", "### 2. Per error type", "", "Rates are detection (any severity) for code and judge; strict and blocking are for the system. "
                f"† = {FEW} errors or fewer: qualitative. `–` = that detector cannot report the accepted checks.", ""]
        rows = [
            [
                row["error_type"] + (" †" if row["n"] <= FEW else ""), row["severity"], row["detector"], row["n"],
                pct(row["code"]), pct(row["judge"]), pct(row["strict"]), pct(row["blocking"]), pct(row["tags"]),
            ]
            for row in result["by_type"]
        ]
        out.append(_table(["error type", "severity", "detector", "n", "code", "judge", "system strict", "system blocking", "tag report"], rows))

        extras = result["extras"]
        if extras["judge_per_text_run"] is None:
            out += ["", "No extra findings data."]
        else:
            out += [
                "",
                "Extra findings on perturbed texts (not counted as false positives: the base may have its own defects): "
                f"judge {extras['judge_per_text_run']:.2f} per text and run, by severity {extras['judge_by_severity']}.",
            ]
        if extras["code_findings"]:
            out += ["", "**Code findings that the dataset does not expect** (the builder's oracle should have prevented them):", ""]
            out += [f"- {line}" for line in extras["code_findings"]]

        golden = result["golden"]
        out += ["", "### 3. False positives on golden bases", ""]
        if not golden.get("text_runs"):
            out.append("No judge run on golden bases.")
        else:
            status = (
                "adjudicated" if golden["adjudicated"]
                else f"**{golden['verdicts'].get('pending', 0)} findings still pending: they count as false positives**"
            )
            out.append(_table(
                ["", "texts flagged", "with a blocking finding"],
                [
                    ["all findings (before adjudication)", pct(golden["flagged_raw"]), pct(golden["blocking_raw"])],
                    [f"false positives ({status})", pct(golden["flagged"]), pct(golden["blocking"])],
                ],
            ))
            out += ["", f"{golden['texts']} golden texts, {golden['text_runs']} text-runs, {golden['findings']} findings "
                    f"({golden['unique_findings']} distinct); verdicts {golden['verdicts']}. "
                    f"Texts with a false positive in at least one run: {golden['flagged_in_any_run']}."]
            if golden["code_errors_on_golden"]:
                out += ["", "**The code checks report errors on golden bases (they were accepted with 0):**", ""]
                out += [f"- {line}" for line in golden["code_errors_on_golden"]]

        judge = result["judge"]
        out += ["", "### 4. The judge call", ""]
        failed = f", failed {judge['failed']}" if judge["failed"] else ""
        out.append(f"{judge['ok']}/{judge['calls']} calls completed{failed}; {judge['retried_calls']} needed more than one request.")
        if judge["ok"]:
            latency, tokens = judge["latency_seconds"], judge["tokens"]
            out += [
                "",
                f"- Findings that quote the text (excerpt found, not counting completeness): {pct(judge['localization_of_findings'])} of {judge['localization_of_findings_n']}.",
                f"- Judge hits on injected errors that point at the error (excerpt overlap): {pct(judge['localization_of_hits'])} of {judge['localization_of_hits_n']}.",
                f"- Latency of the last request: mean {latency['mean']:.1f} s, p50 {latency['p50']:.1f}, p95 {latency['p95']:.1f}, max {latency['max']:.1f}.",
                "- Share above the timeout: " + ", ".join(
                    f"{pct(share)} over {seconds}" for seconds, share in judge["share_over_timeout"].items()
                ) + f" (production JUDGE_TIMEOUT_SECONDS = {meta['production_judge_timeout_seconds']}).",
                f"- Tokens per call: {tokens['input_mean']:.0f} in, {tokens['output_mean']:.0f} out ({tokens['input_total']} / {tokens['output_total']} in total).",
            ]

        tags = result["tag_detector"]
        out += ["", "### 5. Free signal: TagReport.untagged_unknown_ids", ""]
        out.append(
            f"Found {tags['found']} of {tags['n']} `untagged_unknown_pathway` errors. "
            f"Flags on golden bases: {tags['false_flags_on_golden'] or 'none'}."
        )

    return "\n".join(out) + "\n"
