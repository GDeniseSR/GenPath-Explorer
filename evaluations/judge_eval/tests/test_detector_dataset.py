"""Tests of the dataset builder with a synthetic Facts (no model, no API)."""

import re
from pathlib import Path

import pytest

from evaluations.judge_eval.build_dataset.models import (
    AssignedError,
    Catalog,
    GoldenBase,
    Guide,
    TargetRef,
)
from evaluations.judge_eval.build_dataset.plan import (
    build_plan,
    omission_budget,
    required_items,
)
from evaluations.judge_eval.build_dataset.textutil import (
    diff_units,
    display_to_raw,
    sections_sha,
    split_units,
)
from evaluations.judge_eval.build_dataset.validate import GuideValidator
from evaluations.judge_eval.build_dataset.workspace import (
    extract_json_object,
    load_model,
)
from src.explanation.checks import check_explanation
from src.explanation.sections import complete_sections

CATALOG_PATH = Path(__file__).parents[1] / "datasets" / "error_catalog.json"
CELLS = ["NK", "CD8T", "Monocito"]


def make_facts(same: int, opposite: int, mixed: int, specific: int, genes: int) -> dict:
    def entry(name: str, nes: float) -> dict:
        return {
            "name": name,
            "direction": "enriched" if nes > 0 else "suppressed",
            "nes": nes,
            "significance": 0.01,
        }

    def pathway(pid: str, pattern: str, entries: list[dict]) -> dict:
        return {
            "pathway_id": pid,
            "pattern": pattern,
            "cell_types": entries,
            "common_genes": ["GENE1", "GENE2"] if pattern != "specific" else None,
            "common_gene_count": 2 if pattern != "specific" else None,
            "pct_common_over_union": 33 if pattern != "specific" else None,
        }

    pathways = (
        [pathway(f"HALLMARK_SAME_{i}", "same", [entry("NK", 1.5 + i / 10), entry("CD8T", 1.6 + i / 10)]) for i in range(same)]
        + [pathway(f"HALLMARK_OPP_{i}", "opposite", [entry("NK", 1.4 + i / 10), entry("CD8T", -1.7 - i / 10)]) for i in range(opposite)]
        + [pathway(f"HALLMARK_MIX_{i}", "mixed", [entry("NK", 1.3), entry("CD8T", -1.8 - i / 10), entry("Monocito", 1.2)]) for i in range(mixed)]
        + [pathway(f"HALLMARK_SPEC_{i}", "specific", [entry(CELLS[i % 3], 2.1 + i / 10)]) for i in range(specific)]
    )
    return {
        "collection": "hallmark",
        "filters": {},
        "cell_types": [{"name": c, "significance_source": "padj", "significant_pathways": 7 + i} for i, c in enumerate(CELLS)],
        "similarity": [
            {"cell_type_a": "NK", "cell_type_b": "CD8T", "concordant_pathways": 6, "opposite_pathways": 3, "jaccard_signed": 0.31, "overlap_signed": 0.47, },
        ],
        "pathways": pathways,
        "recurring_genes": [
            {"gene": f"GENE{i}", "cell_type_count": 2, "pathway_count": 3 + i,
             "appears_in": {"NK": [pathways[0]["pathway_id"]], "CD8T": [pathways[1]["pathway_id"]]}}
            for i in range(1, genes + 1)
        ],
        "omitted": {"pathways": 0, "recurring_genes": 0},
    }


def make_golden(base_id: str, **sizes: int) -> GoldenBase:
    facts = make_facts(**sizes)
    return GoldenBase(base_id=base_id, size="medium", facts=facts, sections=complete_sections(facts, {}), draft_errors=0)


@pytest.fixture(scope="module")
def catalog() -> Catalog:
    return load_model(CATALOG_PATH, Catalog)


@pytest.fixture(scope="module")
def golden() -> GoldenBase:
    return make_golden("medium_1", same=6, opposite=3, mixed=2, specific=4, genes=7)  # 15 + 7 = 22 items


# ------------------------------------------------------------------ helpers


def test_fixture_golden_is_clean(golden):
    assert check_explanation(golden.typed_facts(), golden.sections) == []


def test_display_to_raw():
    assert display_to_raw('a <pw id="HALLMARK_X_Y">X y</pw> b <g>STAT1</g>') == "a <pw>HALLMARK_X_Y</pw> b <g>STAT1</g>"


def test_units_and_diff():
    old, new = "Uno. Dos.\n- Tres.", "Uno. Dos cambiado.\n- Tres."
    assert [u.text for u in split_units(old)] == ["Uno.", "Dos.", "- Tres."]
    hunks = diff_units(old, new)
    assert len(hunks) == 1 and hunks[0].old_text == "Dos." and hunks[0].new_text == "Dos cambiado."


def test_extract_json_from_chat_text():
    assert extract_json_object('Claro:\n```json\n{"a": {"b": 1}}\n```\nListo') == {"a": {"b": 1}}


def test_required_items_mirror_the_omission_check(golden):
    facts = golden.typed_facts()
    errors = [e for e in check_explanation(facts, {s: "x" for s in golden.sections}) if e.section]
    by_name = {(e.section, e.severity): 0 for e in errors}
    for item in required_items(facts):
        match = [e for e in errors if item.name in e.message]
        assert len(match) == 1
        assert (match[0].section, match[0].severity) == (item.section, item.severity)
    assert len(by_name) >= 1


def test_omission_budget():
    assert (omission_budget(8), omission_budget(10), omission_budget(22), omission_budget(30)) == (0, 1, 2, 3)


# ------------------------------------------------------------------ plan


def test_plan_respects_budgets(catalog):
    bases = [make_golden(f"small_{i}", same=3, opposite=1, mixed=1, specific=2, genes=0) for i in (1, 2)]  # 7 items
    bases += [make_golden(f"medium_{i}", same=6, opposite=3, mixed=2, specific=4, genes=7) for i in (1, 2)]
    bases += [make_golden(f"big_{i}", same=10, opposite=6, mixed=4, specific=8, genes=10) for i in (1, 2)]
    bases += [make_golden(f"edge_{i}", same=5, opposite=4, mixed=3, specific=3, genes=8) for i in (1, 2)]
    plan = build_plan(catalog, bases)
    sizes = {b.base_id: len(required_items(b.typed_facts())) for b in bases}

    assert len(plan.guides) == 24
    assert sum(len(g.errors) for g in plan.guides) == catalog.total_errors
    for guide in plan.guides:
        kinds = [catalog.error_types[e.error_type].mode for e in guide.errors]
        assert len(guide.errors) <= 5
        assert len({e.error_id for e in guide.errors}) == len(guide.errors)
        if "omit_coverage" in kinds:
            assert "omit_entity" not in kinds
        else:
            omitted = sum(len(e.targets) for e in guide.errors if catalog.error_types[e.error_type].mode == "omit_entity")
            assert omitted <= omission_budget(sizes[guide.base_id])
    assert build_plan(catalog, bases) == plan  # deterministic


# ------------------------------------------------------------------ validator


def remove_entity(sections: dict[str, str], kind_tag: str) -> dict[str, str]:
    """Drops an entity from every section the way the omission errors ask for."""

    out = {}
    for name, text in sections.items():
        lines = []
        for line in text.splitlines():
            if line.startswith(f"- {kind_tag}"):
                continue
            lines.append(re.sub(rf"{re.escape(kind_tag)}( \(NES [^)]*\))?(; |, )?", "", line))
        out[name] = "\n".join(lines)
    return out


def guide_for(golden: GoldenBase, catalog: Catalog, *errors: tuple[str, str | None, list[TargetRef]]) -> Guide:
    assigned = [
        AssignedError(
            error_id=f"err_01_{i}", error_type=etype, severity=catalog.error_types[etype].severity,
            check=catalog.error_types[etype].check, section=section, targets=targets,
        )
        for i, (etype, section, targets) in enumerate(errors, start=1)
    ]
    return Guide(guide_id="guide_01", base_id=golden.base_id, golden_sha=sections_sha(golden.sections), errors=assigned)


def reply_json(guide: Guide, sections: dict[str, str], **per_error: dict) -> str:
    import json

    errors = []
    for error in guide.errors:
        entry = {"error_id": error.error_id, "error_type": error.error_type, "severity": error.severity,
                 "section": error.section, "excerpt": None, "message": "Mensaje de prueba.", "entity": None}
        entry.update(per_error.get(error.error_id, {}))
        errors.append(entry)
    return json.dumps({"guide_id": guide.guide_id, "base_id": guide.base_id, "sections": sections, "errors": errors})


def validate(golden, catalog, guide, sections, **per_error):
    return GuideValidator(catalog, golden, guide).validate(reply_json(guide, sections, **per_error))


def test_valid_multi_error_reply(golden, catalog):
    guide = guide_for(
        golden, catalog,
        ("tagged_unknown_gene", "common_genes", []),
        ("inverted_direction", "similarities", []),
        ("specific_pathway_omission", "differences", [TargetRef(kind="pathway", name="HALLMARK_SPEC_0")]),
    )
    sections = remove_entity(golden.sections, "<pw>HALLMARK_SPEC_0</pw>")
    sections["common_genes"] += "\nDestaca además <g>BRCA99</g>."
    first = next(u for u in split_units(sections["similarities"]) if "enriquecida" in u.text)
    inverted = first.text.replace("enriquecida", "suprimida", 1)
    sections["similarities"] = sections["similarities"].replace(first.text, inverted, 1)

    result = validate(
        golden, catalog, guide, sections,
        err_01_1={"excerpt": "Destaca además <g>BRCA99</g>.", "entity": "BRCA99"},
        err_01_2={"excerpt": inverted},
    )
    assert result.ok, [str(i) for i in result.issues]
    assert result.case and len(result.case.errors) == 3
    assert "HALLMARK_SPEC_0" in result.case.errors[2].diff_hunk


def test_near_miss_name_is_rejected(golden, catalog):
    guide = guide_for(golden, catalog, ("tagged_unknown_gene", "common_genes", []))
    sections = {**golden.sections, "common_genes": golden.sections["common_genes"] + "\nDestaca <g>gene1</g>."}
    result = validate(golden, catalog, guide, sections, err_01_1={"excerpt": "Destaca <g>gene1</g>.", "entity": "gene1"})
    assert not result.ok and any("does not report" in str(i) for i in result.issues)


def test_unrequested_change_is_rejected(golden, catalog):
    guide = guide_for(golden, catalog, ("redundancy_repetition", "summary", []))
    first = split_units(golden.sections["summary"])[0].text
    sections = {**golden.sections, "summary": golden.sections["summary"] + "\n" + first,
                "differences": golden.sections["differences"].replace("NES 1,3", "NES 7,77", 1)}
    result = validate(golden, catalog, guide, sections, err_01_1={"excerpt": first})
    messages = " ".join(str(i) for i in result.issues)
    assert not result.ok and "Unrequested change in `differences`" in messages and "Unrequested error found by the code" in messages


def test_excerpt_must_be_in_the_output(golden, catalog):
    guide = guide_for(golden, catalog, ("causal_biological_claim", "summary", []))
    sections = {**golden.sections, "summary": golden.sections["summary"] + "\nLa ruta provoca inflamación."}
    result = validate(golden, catalog, guide, sections, err_01_1={"excerpt": "otra cosa"})
    assert any("not in the output" in str(i) for i in result.issues)


def test_coverage_error_and_too_many_omissions(golden, catalog):
    targets = [TargetRef(kind="pathway", name=f"HALLMARK_SPEC_{i}") for i in range(3)]
    sections = dict(golden.sections)
    for target in targets:
        sections = remove_entity(sections, f"<pw>{target.name}</pw>")

    coverage = guide_for(golden, catalog, ("coverage_below_threshold", None, targets))
    assert validate(golden, catalog, coverage, sections).ok

    single = guide_for(golden, catalog, ("specific_pathway_omission", "differences", targets[:1]))
    result = validate(golden, catalog, single, sections)
    assert not result.ok  # Two more items than assigned disappeared and coverage fell below 90%.


def test_count_expands_a_config():
    from evaluations.judge_eval.build_dataset.models import GenerationConfigs

    base = {"size": "small", "dataset_id": 1, "request": {}}
    configs = GenerationConfigs.model_validate({
        "api_url": "http://x", "default_settings": {},
        "bases": [{**base, "base_id": "a", "count": 3}, {**base, "base_id": "b"}],
    })
    assert [b.base_id for b in configs.expanded()] == ["a_01", "a_02", "a_03", "b"]
    with pytest.raises(ValueError):
        GenerationConfigs.model_validate({"api_url": "x", "default_settings": {},
                                          "bases": [{**base, "base_id": "a", "count": 2}, {**base, "base_id": "a_01"}]})


def test_default_request_is_merged():
    from evaluations.judge_eval.build_dataset.models import GenerationConfigs

    configs = GenerationConfigs.model_validate({
        "api_url": "http://x", "default_settings": {}, "default_request": {"collection": "hallmark", "direction": "all"},
        "bases": [{"base_id": "a", "size": "small", "dataset_id": 1, "request": {"direction": "up", "cell_types": ["NK"]}}],
    })
    assert configs.expanded()[0].request == {"collection": "hallmark", "direction": "up", "cell_types": ["NK"]}


# ------------------------------------------------------------------ accepting problems


def test_waived_problem_does_not_block(golden, catalog):
    guide = guide_for(golden, catalog, ("tagged_unknown_gene", "common_genes", []))
    sections = {**golden.sections, "common_genes": golden.sections["common_genes"] + "\nDestaca <g>gene1</g>."}
    reply = reply_json(guide, sections, err_01_1={"excerpt": "Destaca <g>gene1</g>.", "entity": "gene1"})

    blocked = GuideValidator(catalog, golden, guide).validate(reply)
    assert blocked.case is None and blocked.issues
    ids = frozenset(issue.id for issue in blocked.issues)
    assert len(ids) == len(blocked.issues)  # ids are distinct

    accepted = GuideValidator(catalog, golden, guide, ids).validate(reply)
    assert accepted.ok and accepted.case is not None
    assert {i.id for i in accepted.waived} == ids

    # Only the accepted ones: a different problem still blocks.
    partial = GuideValidator(catalog, golden, guide, frozenset({"nope00"})).validate(reply)
    assert partial.case is None


def test_cli_accept(golden, catalog, tmp_path):
    import json

    from evaluations.judge_eval.build_dataset.cli import main
    from evaluations.judge_eval.build_dataset.workspace import Workspace, write_json
    from evaluations.judge_eval.build_dataset.models import Plan

    ws = Workspace(tmp_path)
    (tmp_path / "datasets").mkdir()
    (tmp_path / "datasets" / "error_catalog.json").write_text(CATALOG_PATH.read_text(encoding="utf-8"), encoding="utf-8")
    write_json(ws.golden_bases_path, [golden])
    guide = guide_for(golden, catalog, ("tagged_unknown_gene", "common_genes", []))
    write_json(ws.plan_path, Plan(seed=1, guides=[guide]))
    sections = {**golden.sections, "common_genes": golden.sections["common_genes"] + "\nDestaca <g>gene1</g>."}
    reply = ws.file("replies/perturb", guide.guide_id, ".json")
    reply.parent.mkdir(parents=True)
    reply.write_text(reply_json(guide, sections, err_01_1={"excerpt": "Destaca <g>gene1</g>.", "entity": "gene1"}), encoding="utf-8")

    main(["--root", str(tmp_path), "perturb-ingest"])
    assert not ws.dataset_path.exists()

    with pytest.raises(SystemExit):  # a mistyped id is reported, nothing is saved
        main(["--root", str(tmp_path), "perturb-ingest", "--accept", "guide_01#zzzzzz"])
    assert not ws.waivers_path.exists()

    main(["--root", str(tmp_path), "perturb-ingest", "--accept-all", "guide_01"])
    assert ws.dataset_path.exists() and json.loads(ws.waivers_path.read_text())["guide_01"]
