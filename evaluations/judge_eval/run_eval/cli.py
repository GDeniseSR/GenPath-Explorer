"""Command line of the judge evaluation: `run` (calls the judge), `report` (numbers) and `status`.

    python -m evaluations.judge_eval.run_eval run --model gemini/gemini-flash-lite-latest --runs 3
    python -m evaluations.judge_eval.run_eval report
"""

import argparse
import json
from collections import Counter
from pathlib import Path

from evaluations.judge_eval.build_dataset.workspace import Workspace, load_catalog, write_text
from evaluations.judge_eval.run_eval.cases import EvalCase, load_cases, prepare
from evaluations.judge_eval.run_eval.judge_run import (
    DEFAULT_TIMEOUT_SECONDS,
    CallSettings,
    Checkpoint,
    check_api_keys,
    model_name,
    parse_model,
    run_judges,
    use_env_api_keys,
)
from evaluations.judge_eval.run_eval.report import (
    build_results,
    load_adjudication,
    merge_adjudication,
    render_markdown,
    write_adjudication,
)
from src.api.models.explanation_models import ExplanationSettings


def eval_dir(ws: Workspace) -> Path:
    return ws.root / "work" / "judge_eval"


def checkpoint_path(ws: Workspace, args: argparse.Namespace) -> Path:
    return args.checkpoint or eval_dir(ws) / "judge_runs.jsonl"


def select_cases(ws: Workspace, args: argparse.Namespace) -> list[EvalCase]:
    cases = load_cases(ws, golden_only=args.golden_only)
    if args.cases:
        unknown = set(args.cases) - {c.case_id for c in cases}
        if unknown:
            raise SystemExit(f"Unknown case ids {sorted(unknown)}.")
        cases = [c for c in cases if c.case_id in args.cases]
    return cases


def cmd_run(ws: Workspace, args: argparse.Namespace) -> None:
    default_judge = ExplanationSettings().judge
    models = [parse_model(spec) for spec in args.model] or ([default_judge] if default_judge else [])
    use_env_api_keys()
    check_api_keys(models)

    cases = select_cases(ws, args)
    print(f"[run] {len(cases)} cases x {args.runs} runs x {len(models)} model(s): {', '.join(map(model_name, models))}")
    run_judges(
        cases, models, args.runs, Checkpoint(checkpoint_path(ws, args)),
        CallSettings(args.timeout, args.retries, args.retry_wait, args.cooldown),
        workers=args.workers,
    )
    print("[run] done. Next: `report`.")


def cmd_report(ws: Workspace, args: argparse.Namespace) -> None:
    cases = select_cases(ws, args)
    catalog = load_catalog(ws)
    checkpoint = Checkpoint(checkpoint_path(ws, args))
    case_ids = {c.case_id for c in cases}
    records = [
        r for r in checkpoint.records.values()
        if r.case_id in case_ids and (not args.model or r.model in {model_name(parse_model(m)) for m in args.model})
    ]
    if not records:
        raise SystemExit(f"No judge calls in {checkpoint.path} for these cases: run `run` first.")

    prepared = {case.case_id: prepare(case) for case in cases}
    adjudication_path = args.adjudication or eval_dir(ws) / "adjudication.json"
    golden_ids = {c.case_id for c in cases if c.kind == "golden"}
    adjudication = merge_adjudication(load_adjudication(adjudication_path), records, golden_ids)
    write_adjudication(adjudication_path, adjudication)

    runs_requested = args.runs or max(r.run for r in records)
    results = build_results(cases, prepared, records, catalog, runs_requested, adjudication)
    markdown = render_markdown(results)
    write_text(eval_dir(ws) / "report.json", json.dumps(results, ensure_ascii=False, indent=2) + "\n")
    write_text(eval_dir(ws) / "report.md", markdown)

    pending = sum(1 for entry in adjudication.values() if not entry.get("verdict"))
    print(markdown)
    print(f"[report] written in {eval_dir(ws)} (report.md, report.json).")
    if pending:
        print(f"[report] {pending} findings on golden bases need a verdict in {adjudication_path}: "
              "set \"verdict\" to real_error or false_positive and run `report` again.")


def cmd_status(ws: Workspace, args: argparse.Namespace) -> None:
    cases = select_cases(ws, args)
    checkpoint = Checkpoint(checkpoint_path(ws, args))
    ids = {c.case_id for c in cases}
    by_model: dict[str, Counter] = {}
    for record in checkpoint.records.values():
        if record.case_id in ids:
            by_model.setdefault(record.model, Counter())[record.status] += 1
    if not by_model:
        print(f"{len(cases)} cases, no judge calls yet in {checkpoint.path}.")
    for model, counts in by_model.items():
        expected = len(cases) * (args.runs or 1)
        print(f"{model}: {dict(counts)} (cases x runs asked: {expected})")


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="run_eval", description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--root", type=Path, default=Path("evaluations/judge_eval"), help="the judge_eval directory")
    commands = parser.add_subparsers(dest="command", required=True)

    def common(sub: argparse.ArgumentParser) -> None:
        sub.add_argument("--golden-only", action="store_true", help="only the golden bases (false positives)")
        sub.add_argument("--cases", nargs="+", default=[], metavar="CASE_ID", help="only these cases")
        sub.add_argument("--checkpoint", type=Path, help="JSONL of the judge calls (default: work/judge_eval/judge_runs.jsonl)")

    run = commands.add_parser("run", help="call the judge on every case R times (resumable)")
    common(run)
    run.add_argument("--model", action="append", default=[], metavar="PROVIDER/MODEL",
                     help="judge to evaluate, repeatable (default: the app's default judge)")
    run.add_argument("--runs", type=int, default=3, help="R: repeats per case and model (spec: 3-4)")
    run.add_argument("--timeout", type=float, default=DEFAULT_TIMEOUT_SECONDS, help="seconds per request (spec: at least 60)")
    run.add_argument("--workers", type=int, default=1, help="parallel calls (mind the rate limits)")
    run.add_argument("--retries", type=int, default=3, help="extra calls after a rate limit or an unavailable provider")
    run.add_argument("--retry-wait", type=float, default=30, help="seconds before such a retry")
    run.add_argument("--cooldown", type=float, default=0, help="seconds to wait after each call")
    run.set_defaults(function=cmd_run)

    report = commands.add_parser("report", help="recall, per-type matrix, false positives, latency")
    common(report)
    report.add_argument("--model", action="append", default=[], metavar="PROVIDER/MODEL", help="only these models")
    report.add_argument("--runs", type=int, default=0, help="runs requested, for the header (default: the most seen)")
    report.add_argument("--adjudication", type=Path, help="verdicts on golden findings (default: work/judge_eval/adjudication.json)")
    report.set_defaults(function=cmd_report)

    status = commands.add_parser("status", help="how many judge calls are done")
    common(status)
    status.add_argument("--runs", type=int, default=0)
    status.set_defaults(function=cmd_status)

    args = parser.parse_args(argv)
    args.function(Workspace(args.root), args)
    return 0
