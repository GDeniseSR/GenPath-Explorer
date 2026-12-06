"""Command line: one command per step of judge_eval/build_dataset_spec.md."""

import argparse
from collections import Counter
from pathlib import Path

from evaluations.judge_eval.build_dataset.collect import collect_all
from evaluations.judge_eval.build_dataset.golden import (
    apply_changes,
    make_golden_prompt,
    validate_golden_reply,
)
from evaluations.judge_eval.build_dataset.models import (
    DatasetCase,
    GoldenBase,
    GoldenDraft,
    GoldenReply,
    Plan,
)
from evaluations.judge_eval.build_dataset.plan import PlanError, build_plan
from evaluations.judge_eval.build_dataset.prompts import fix_prompt, perturbation_prompt
from evaluations.judge_eval.build_dataset.validate import GuideValidator, fix_issues
from evaluations.judge_eval.build_dataset.workspace import (
    Workspace,
    load_catalog,
    load_configs,
    load_model,
    parse_reply,
    read_json,
    write_json,
    write_text,
)


def _drafts(ws: Workspace) -> list[GoldenDraft]:
    configs = load_configs(ws)
    paths = [ws.file("drafts", base.base_id, ".json") for base in configs.expanded()]
    missing = [p.name for p in paths if not p.exists()]
    if missing:
        raise SystemExit(f"Missing drafts {missing}: run `collect` first.")
    return [load_model(path, GoldenDraft) for path in paths]


def _has_reply(path: Path) -> bool:
    """A reply file exists and is not just the empty placeholder."""

    return path.exists() and bool(path.read_text(encoding="utf-8").strip())


def _create_placeholder(path: Path) -> None:
    """Empty file to paste the reply into. An existing one (maybe with a reply) is never touched."""

    if not path.exists():
        write_text(path, "")


def cmd_collect(ws: Workspace, args: argparse.Namespace) -> None:
    result = collect_all(ws, load_configs(ws), force=args.force, only=frozenset(args.only))
    if result.failed:
        lines = "\n".join(f"  {base_id}: {reason[:200]}" for base_id, reason in result.failed.items())
        raise SystemExit(f"{len(result.failed)} bases failed. Rerun `collect` to retry only those:\n{lines}")


def cmd_golden_prompts(ws: Workspace, args: argparse.Namespace) -> None:
    min_similarity = load_catalog(ws).golden_min_similarity
    for draft in _drafts(ws):
        path = ws.file("prompts/golden", draft.base_id, ".md")
        write_text(path, make_golden_prompt(draft, min_similarity))
        _create_placeholder(ws.file("replies/golden", draft.base_id, ".json"))
        print(f"[golden-prompts] {path}  -> save the reply in {ws.file('replies/golden', draft.base_id, '.json')}")


def cmd_golden_ingest(ws: Workspace, args: argparse.Namespace) -> None:
    min_similarity = load_catalog(ws).golden_min_similarity
    bases: list[GoldenBase] = []

    for draft in _drafts(ws):
        reply = ws.file("replies/golden", draft.base_id, ".json")
        fix = ws.file("prompts/golden", draft.base_id, ".fix.md")
        if not _has_reply(reply):
            print(f"[golden] {draft.base_id}: waiting for {reply}")
            continue

        result = validate_golden_reply(draft, reply.read_text(encoding="utf-8"), min_similarity)
        for warning in result.warnings:
            print(f"[golden] {draft.base_id}: warning: {warning}")
        if result.base is None:
            write_text(fix, fix_prompt(result.issues, "JSON"))
            print(f"[golden] {draft.base_id}: {len(result.issues)} problems -> paste {fix} into the same chat")
            continue

        fix.unlink(missing_ok=True)
        bases.append(result.base)
        print(f"[golden] {draft.base_id}: OK")

    total = len(load_configs(ws).expanded())
    if len(bases) == total:
        write_json(ws.golden_bases_path, bases)
        print(f"[golden] all {total} bases are valid -> {ws.golden_bases_path}")
    else:
        print(f"[golden] {len(bases)}/{total} valid")


def cmd_golden_apply(ws: Workspace, args: argparse.Namespace) -> None:
    """Rewrite `sections` of replies/golden/<base>.json from the original text + its (hand-edited) `changes` list.

    Without ids it does every base that has a reply."""

    drafts = {draft.base_id: draft for draft in _drafts(ws)}
    unknown = [base_id for base_id in args.base_ids if base_id not in drafts]
    if unknown:
        raise SystemExit(f"Unknown bases {unknown}")
    failed = False
    for base_id in args.base_ids or list(drafts):
        path = ws.file("replies/golden", base_id, ".json")
        if not _has_reply(path):
            print(f"[golden-apply] {base_id}: no reply, skipped")
            continue
        text = path.read_text(encoding="utf-8")
        sections, problems, warnings = apply_changes(drafts[base_id], parse_reply(text, GoldenReply))
        for warning in warnings:
            print(f"[golden-apply] {base_id}: warning: {warning}")
        if problems:
            failed = True
            print(f"[golden-apply] {base_id}: NOT written:\n    " + "\n    ".join(problems))
            continue
        data = read_json(path)
        write_text(path.with_suffix(".json.bak"), text)
        write_json(path, {**data, "sections": sections})
        print(f"[golden-apply] {base_id}: {len(data.get('changes', []))} changes applied (old reply: {path.name}.bak)")
    if failed:
        raise SystemExit(1)


def _golden_bases(ws: Workspace) -> list[GoldenBase]:
    if not ws.golden_bases_path.exists():
        raise SystemExit("golden_bases.json does not exist yet: finish `golden-ingest` first.")
    return [GoldenBase.model_validate(item) for item in read_json(ws.golden_bases_path)]


def cmd_plan(ws: Workspace, args: argparse.Namespace) -> None:
    if ws.plan_path.exists() and not args.force:
        raise SystemExit(f"{ws.plan_path} exists. Use --force to replace it (replies already made may become invalid).")
    try:
        plan = build_plan(load_catalog(ws), _golden_bases(ws))
    except PlanError as error:
        raise SystemExit(f"Plan impossible: {error}")
    write_json(ws.plan_path, plan)
    print(f"[plan] {len(plan.guides)} guides, {sum(len(g.errors) for g in plan.guides)} errors -> {ws.plan_path}")
    for guide in plan.guides:
        print(f"  {guide.guide_id} ({guide.base_id}): " + ", ".join(e.error_type for e in guide.errors))


def _plan(ws: Workspace) -> Plan:
    if not ws.plan_path.exists():
        raise SystemExit("No plan: run `plan` first.")
    return load_model(ws.plan_path, Plan)


def cmd_perturb_prompts(ws: Workspace, args: argparse.Namespace) -> None:
    catalog, golden = load_catalog(ws), {b.base_id: b for b in _golden_bases(ws)}
    for guide in _plan(ws).guides:
        path = ws.file("prompts/perturb", guide.guide_id, ".md")
        write_text(path, perturbation_prompt(guide, golden[guide.base_id], catalog))
        _create_placeholder(ws.file("replies/perturb", guide.guide_id, ".json"))
    print(f"[perturb-prompts] written in {ws.work / 'prompts' / 'perturb'}; save replies in {ws.work / 'replies' / 'perturb'}/<guide_id>.json")


def _load_waivers(ws: Workspace) -> dict[str, dict[str, str]]:
    return read_json(ws.waivers_path) if ws.waivers_path.exists() else {}


def _accept_issues(ws: Workspace, args: argparse.Namespace, catalog, golden, plan: Plan) -> None:
    """Saves the problems that the user decided are fine: `--accept guide_03#ab12cd ...` or `--accept-all guide_03`."""

    waivers = _load_waivers(ws)
    wanted = set(args.accept)
    for guide in plan.guides:
        reply = ws.file("replies/perturb", guide.guide_id, ".json")
        if not _has_reply(reply) or not (wanted or guide.guide_id in args.accept_all):
            continue
        known = frozenset(waivers.get(guide.guide_id, {}))
        validation = GuideValidator(catalog, golden[guide.base_id], guide, known).validate(reply.read_text(encoding="utf-8"))
        for issue in validation.issues:
            if f"{guide.guide_id}#{issue.id}" in wanted or guide.guide_id in args.accept_all:
                waivers.setdefault(guide.guide_id, {})[issue.id] = str(issue)
                wanted.discard(f"{guide.guide_id}#{issue.id}")
    if wanted:
        raise SystemExit(f"Not current problems of any reply (already accepted, fixed or mistyped): {sorted(wanted)}")
    unknown = set(args.accept_all) - {g.guide_id for g in plan.guides}
    if unknown:
        raise SystemExit(f"Unknown guides {sorted(unknown)}")
    write_json(ws.waivers_path, waivers)


def cmd_perturb_ingest(ws: Workspace, args: argparse.Namespace) -> None:
    catalog, golden, plan = load_catalog(ws), {b.base_id: b for b in _golden_bases(ws)}, _plan(ws)
    if args.accept or args.accept_all:
        _accept_issues(ws, args, catalog, golden, plan)
    waivers = _load_waivers(ws)
    cases: list[DatasetCase] = []

    for guide in plan.guides:
        reply = ws.file("replies/perturb", guide.guide_id, ".json")
        fix = ws.file("prompts/perturb", guide.guide_id, ".fix.md")
        if not _has_reply(reply):
            print(f"[perturb] {guide.guide_id}: waiting for {reply}")
            continue

        accepted = frozenset(waivers.get(guide.guide_id, {}))
        validation = GuideValidator(catalog, golden[guide.base_id], guide, accepted).validate(reply.read_text(encoding="utf-8"))
        if validation.case is None:
            write_text(fix, fix_prompt(fix_issues(validation), "JSON with all errors"))
            print(f"[perturb] {guide.guide_id}: {len(validation.issues)} problems -> paste {fix} into the same chat")
            for issue in validation.issues:
                print(f"    {guide.guide_id}#{issue.id}  {issue}")
            print(f"    (if one is fine as it is: `perturb-ingest --accept {guide.guide_id}#<id>`, or `--accept-all {guide.guide_id}`)")
            continue

        fix.unlink(missing_ok=True)
        cases.append(validation.case)
        waived = f" ({len(validation.waived)} accepted problems ignored)" if validation.waived else ""
        print(f"[perturb] {guide.guide_id}: OK{waived}")
        for issue in validation.waived:
            print(f"    accepted {guide.guide_id}#{issue.id}  {issue}")

    if len(cases) == len(plan.guides):
        write_json(ws.dataset_path, cases)
        _summary(cases, catalog)
        print(f"[perturb] dataset complete -> {ws.dataset_path}")
    else:
        print(f"[perturb] {len(cases)}/{len(plan.guides)} valid")


def _summary(cases: list[DatasetCase], catalog) -> None:
    errors = [error for case in cases for error in case.errors]
    print(f"\n{len(cases)} perturbed texts, {len(errors)} errors")
    for label, counter in (
        ("severity", Counter(e.severity for e in errors)),
        ("detector", Counter(e.detector for e in errors)),
    ):
        print(f"  by {label}: {dict(counter)}")


def cmd_status(ws: Workspace, args: argparse.Namespace) -> None:
    configs = load_configs(ws)
    for base in configs.expanded():
        stage = [
            ("draft", ws.file("drafts", base.base_id, ".json").exists()),
            ("golden prompt", ws.file("prompts/golden", base.base_id, ".md").exists()),
            ("reply", _has_reply(ws.file("replies/golden", base.base_id, ".json"))),
            ("fix pending", ws.file("prompts/golden", base.base_id, ".fix.md").exists()),
        ]
        print(f"{base.base_id:14} " + "  ".join(f"{n}={'y' if ok else '-'}" for n, ok in stage))
    print(f"golden_bases.json: {ws.golden_bases_path.exists()}   plan: {ws.plan_path.exists()}   dataset: {ws.dataset_path.exists()}")


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="judge_dataset", description=__doc__)
    parser.add_argument("--root", type=Path, default=Path("evaluations/judge_eval"), help="the evals/ directory")
    commands = parser.add_subparsers(dest="command", required=True)
    for name, function, force in (
        ("collect", cmd_collect, True),
        ("golden-prompts", cmd_golden_prompts, False),
        ("golden-ingest", cmd_golden_ingest, False),
        ("golden-apply", cmd_golden_apply, False),
        ("plan", cmd_plan, True),
        ("perturb-prompts", cmd_perturb_prompts, False),
        ("perturb-ingest", cmd_perturb_ingest, False),
        ("status", cmd_status, False),
    ):
        sub = commands.add_parser(name)
        if force:
            sub.add_argument("--force", action="store_true")
        if name == "golden-apply":
            sub.add_argument("base_ids", nargs="*", metavar="BASE_ID", help="default: all")
        if name == "perturb-ingest":
            sub.add_argument("--accept", nargs="+", default=[], metavar="GUIDE#ID",
                             help="accept these problems as they are (ids are printed with the problems)")
            sub.add_argument("--accept-all", nargs="+", default=[], metavar="GUIDE_ID",
                             help="accept every current problem of these guides")
        if name == "collect":
            sub.add_argument("--only", nargs="+", default=[], metavar="BASE_ID", help="generate just these ids")
        sub.set_defaults(function=function)

    args = parser.parse_args(argv)
    args.function(Workspace(args.root), args)
    return 0