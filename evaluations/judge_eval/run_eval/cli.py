"""Judge evaluation: `run` calls the judges (resumable), `report` writes work/judge_eval/report.md.

    python -m evaluations.judge_eval.run_eval run --model gemini/gemini-flash-lite-latest --runs 3
    python -m evaluations.judge_eval.run_eval report
"""

import argparse
from collections import Counter, defaultdict
from pathlib import Path

from evaluations.judge_eval.build_dataset.workspace import Workspace, write_text
from evaluations.judge_eval.run_eval.cases import load_cases
from evaluations.judge_eval.run_eval.judge_run import (
    DEFAULT_TIMEOUT_SECONDS,
    Checkpoint,
    check_api_keys,
    parse_model,
    read_history,
    run_judges,
    use_env_api_keys,
)
from evaluations.judge_eval.run_eval.report import build_report, failure_message
from src.api.models.explanation_models import ExplanationSettings


def print_status(cases: list, history: list, runs: int) -> None:
    ids = {c.case_id for c in cases}
    by_model = defaultdict(list)
    for r in history:
        if r.case_id in ids:
            by_model[r.model].append(r)
    if not by_model:
        print(f"{len(cases)} cases, no judge calls yet.")
    for model, calls in sorted(by_model.items()):
        asked = runs or max(r.run for r in calls)
        last = {r.key: r for r in calls}.values()
        ok = [r for r in last if r.ok]
        failed = [r for r in calls if not r.ok]
        print(f"{model}: {len(ok)}/{len(cases) * asked} calls ok, {len(failed)} failed calls in total "
              f"({len(last) - len(ok)} still failed), {len(ids - {r.case_id for r in ok})} cases without any ok run.")
        for why, n in Counter(r.status for r in failed).most_common():
            example = next(r.error for r in failed if r.status == why and r.error)
            print(f"  {why}: {n}  e.g. {failure_message(example)}")


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="run_eval", description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--root", type=Path, default=Path("evaluations/judge_eval"), help="the judge_eval directory")
    parser.add_argument("--checkpoint", type=Path, help="judge calls JSONL (default: work/judge_eval/judge_runs.jsonl)")
    commands = parser.add_subparsers(dest="command", required=True)

    run = commands.add_parser("run", help="call the judge on every case R times (reuses what is already done)")
    run.add_argument("--model", action="append", default=[], metavar="PROVIDER/MODEL", help="repeatable (default: the app's judge)")
    run.add_argument("--runs", type=int, default=3)
    run.add_argument("--timeout", type=float, default=DEFAULT_TIMEOUT_SECONDS)
    run.add_argument("--workers", type=int, default=1)
    run.add_argument("--cooldown", type=float, default=0, help="seconds to wait after each call")
    run.add_argument("--golden-only", action="store_true")
    run.add_argument("--cases", nargs="+", default=[], metavar="CASE_ID")

    report = commands.add_parser("report", help="write report.md from the calls already made")
    report.add_argument("--model", action="append", default=[], metavar="PROVIDER/MODEL", help="only these judges")

    status = commands.add_parser("status", help="calls done and failed per judge, and why")
    status.add_argument("--runs", type=int, default=0, help="runs asked (default: the highest seen)")

    args = parser.parse_args(argv)
    ws = Workspace(args.root)
    path = args.checkpoint or ws.root / "work" / "judge_eval" / "judge_runs.jsonl"

    if args.command == "run":
        default_judge = ExplanationSettings().judge
        models = [parse_model(spec) for spec in args.model] or ([default_judge] if default_judge else [])
        use_env_api_keys()
        check_api_keys(models)
        cases = load_cases(ws, golden_only=args.golden_only)
        if args.cases:
            if unknown := set(args.cases) - {c.case_id for c in cases}:
                raise SystemExit(f"Unknown case ids {sorted(unknown)}.")
            cases = [c for c in cases if c.case_id in args.cases]
        run_judges(cases, models, args.runs, Checkpoint(path), args.timeout, args.workers, args.cooldown)
        print("[run] done. Next: `report`.")
    elif args.command == "status":
        print_status(load_cases(ws), read_history(path), args.runs)
    else:
        if not path.exists():
            raise SystemExit(f"No checkpoint at {path}: run `run` first.")
        markdown = build_report(load_cases(ws), read_history(path), args.model)
        write_text(path.parent / "report.md", markdown)
        print(markdown)
    return 0
