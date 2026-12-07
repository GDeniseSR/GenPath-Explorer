from src.explanation.checks import check_explanation, errors_from_judge
from src.explanation.excerpts import locate_excerpt
from src.explanation.schemas import JudgeFinding, JudgeReport
from src.explanation.tags import (
    KnownNames,
    TagReport,
    normalize_tags,
    trace_summary,
)
from tests.explanation.graph_test import sample_facts


def _known():
    return KnownNames(
        pathways=frozenset({"HALLMARK_P53_PATHWAY", "HALLMARK_X", "KEGG_X"}),
        genes=frozenset({"TP53", "IL6"}),
        cell_types=frozenset({"Fibroblasts", "CD4 T", "B"}),
    )


def test_normalize_tags_repairs_retags_autotags_and_strips_malformed():
    known = _known()
    report = TagReport()
    text = (
        "<pw>p53 pathway</pw> en <c>Fibroblast</c>, <g>HALLMARK_P53_PATHWAY</g>, "
        "<pw>tp53</pw>, bare TP53, bare B, bare CD4 T, <pw>  </pw>, <g>stray "
        "y KEGG_INVENTADA_X sin etiqueta."
    )
    cleaned = normalize_tags(known, text, report)

    assert cleaned == (
        "<pw>HALLMARK_P53_PATHWAY</pw> en <c>Fibroblasts</c>, <pw>HALLMARK_P53_PATHWAY</pw>, "
        "<g>TP53</g>, bare <g>TP53</g>, bare B, bare <c>CD4 T</c>, , stray "
        "y KEGG_INVENTADA_X sin etiqueta."
    )
    summary = report.summary()
    assert summary["all"]["repaired"] == 2  # p53 pathway, Fibroblast
    assert summary["all"]["retagged"] == 2  # HALLMARK_P53_PATHWAY, tp53
    assert summary["all"]["untagged"] == 2  # TP53, CD4 T ("B" skipped because len < 3)
    assert summary["all"]["malformed"] == 2  # empty <pw>  </pw> + stray <g>
    assert summary["untagged_unknown_ids"] == {"count": 1, "examples": ["KEGG_INVENTADA_X"]}


def test_normalize_tags_does_not_repair_ambiguous_near_miss():
    report = TagReport()
    out = normalize_tags(_known(), "<pw>X</pw>", report)
    assert out == "<pw>X</pw>"
    assert report.summary()["pathway"]["unknown"] == 1


def test_trace_summary_keeps_first_clean_rate_and_averages():
    r1 = {"all": {"clean_rate": 0.5, "malformed": 2}, "extra_tags": {"count": 3},
          "untagged_unknown_ids": {"count": 1},
          "pathway": {"clean_rate": 0.5}, "cell_type": {"clean_rate": 0.0}, "gene": {"clean_rate": 1.0}}
    r2 = {"all": {"clean_rate": 1.0, "malformed": 0}, "extra_tags": {"count": 0},
          "untagged_unknown_ids": {"count": 0},
          "pathway": {"clean_rate": 1.0}, "cell_type": {"clean_rate": 1.0}, "gene": {"clean_rate": 1.0}}
    assert trace_summary([r1, r2]) == {
        "tag_clean_rate": 0.5,
        "tag_clean_rate_pathway": 0.5,
        "tag_clean_rate_cell_type": 0.0,
        "tag_clean_rate_gene": 1.0,
        "tag_clean_rate_avg": 0.75,
        "tag_untagged_unknown_ids": 1,
        "tag_extra_tags": 3,
        "tag_malformed": 2,
    }


def test_locate_excerpt_matches_across_tags_and_markdown_and_expands_tag():
    text = "La ruta **<pw>HALLMARK_P53_PATHWAY</pw>** en <c>Fibroblasts</c>."
    assert locate_excerpt(text, "HALLMARK_P53_PATHWAY en Fibroblasts") == "<pw>HALLMARK_P53_PATHWAY</pw>** en <c>Fibroblasts</c>"
    assert locate_excerpt(text, "P53_PATHWAY") == "<pw>HALLMARK_P53_PATHWAY</pw>"
    assert locate_excerpt(text, "no existe") is None


def test_check_explanation_unknown_entities_numbers_and_unicode_minus():
    facts = sample_facts()
    facts["cell_types"][0]["name"] = "CD4 T"
    facts["pathways"][0]["cell_types"][0]["name"] = "CD4 T"
    facts["pathways"][0]["common_genes"] = ["TP53", "IL6"]
    sections = {
        "summary": "Hallmark analiza 2 tipos y 2 rutas (1 mismo sentido, 1 opuesto).",
        "similarities": "<pw>HALLMARK_P53_PATHWAY</pw> en <c>CD4 T</c> (NES 1,8) con <g>IL6</g> y <g>TP53</g>.",
        "differences": "<pw>HALLMARK_HYPOXIA</pw> (\u22121,7) y NES 3,3 con <g>BAD1</g> en <c>Ghost</c>.",
        "common_genes": "En <g>TP53</g> hay 50 %.",
    }
    errors = check_explanation(facts, sections)
    by_check = {(e.check, e.excerpt): e for e in errors}

    assert ("unknown_gene", "<g>BAD1</g>") in by_check
    assert ("unknown_cell_type", "<c>Ghost</c>") in by_check
    assert ("unknown_number", "NES 3,3") in by_check
    assert not any(e.check == "unknown_number" and e.excerpt != "NES 3,3" for e in errors)


def test_check_omissions_severities_and_min_coverage():
    facts = sample_facts()
    facts["pathways"].append({
        "pathway_id": "HALLMARK_SPEC",
        "pattern": "specific",
        "cell_types": [{"name": "Fibroblasts", "direction": "enriched", "nes": 1.2, "significance": 0.02}],
        "common_genes": None, "common_gene_count": None, "pct_common_over_union": None,
    })
    facts["recurring_genes"] = [
        {"gene": f"G{i}", "cell_type_count": 2, "pathway_count": 3, "appears_in": {}} for i in range(7)
    ]  # Total required = 3 pathways + 7 genes = 10 items.

    all_genes = " ".join(f"<g>G{i}</g>" for i in range(7))
    # 9/10 present (only specific pathway missing) -> minor omission, no coverage error.
    ok_cov = {
        "summary": "", "similarities": "<pw>HALLMARK_P53_PATHWAY</pw>",
        "differences": "<pw>HALLMARK_HYPOXIA</pw>", "common_genes": all_genes,
    }
    errs_90 = check_explanation(facts, ok_cov)
    assert [(e.severity, e.section) for e in errs_90] == [("minor", "differences")]

    # Drop same pathway + G0 (rank < 5) + G5 (rank >= 5) -> 6/10 present -> adds coverage error.
    low_cov = {
        "summary": "", "similarities": "", "differences": "<pw>HALLMARK_HYPOXIA</pw>",
        "common_genes": " ".join(f"<g>G{i}</g>" for i in (1, 2, 3, 4, 6)),
    }
    errs_low = check_explanation(facts, low_cov)
    assert {(e.severity, e.section) for e in errs_low} == {
        ("minor", "differences"), ("serious", "similarities"),
        ("serious", "common_genes"), ("minor", "common_genes"), ("serious", None),
    }


def test_errors_from_judge_forces_completeness_to_minor():
    report = JudgeReport(findings=[
        JudgeFinding(section="summary", excerpt=None, message="Falta.", check="completeness", severity="critical"),
    ])
    [err] = errors_from_judge(report, {"summary": "Texto."})
    assert err.severity == "minor" and err.check == "completeness"


def test_judge_messages_get_their_collection_prefix_back():
    from src.explanation.schemas import JudgeReport

    report = JudgeReport.model_validate({"findings": [
        {"check": "groundedness", "severity": "serious", "section": "summary", "excerpt": "Texto.",
         "message": "E2F_TARGETS no aparece; KEGG_X y HALLMARK_X son distintas."},
    ]})
    ids = ["HALLMARK_E2F_TARGETS", "HALLMARK_X", "KEGG_X"]
    [err] = errors_from_judge(report, {"summary": "Texto."}, ids)
    assert err.message.startswith("HALLMARK_E2F_TARGETS no aparece")
    assert "KEGG_X y HALLMARK_X" in err.message  # Ambiguous names were never stripped: left alone.


def test_normalize_tags_removes_broken_and_extra_tags_without_eating_prose():
    from src.explanation.tags import KnownNames, TagReport, normalize_tags

    known = KnownNames(frozenset({"HALLMARK_X"}), frozenset({"TP53"}), frozenset({"Fibroblasts"}))

    def fix(text):
        return normalize_tags(known, text, TagReport())

    assert fix("<pw>HALLMARK_X</pw></pw y <g>TP53</g>") == "<pw>HALLMARK_X</pw> y <g>TP53</g>"
    assert fix("<pw>HALLMARK_X</pw></pw") == "<pw>HALLMARK_X</pw>"
    assert fix("<v>TP53</v> <c>Fibroblasts</c>") == "<g>TP53</g> <c>Fibroblasts</c>"  # Extra tags go, the retag fixes the kind.
    # Prose with < and > is never swallowed by an unfinished tag.
    assert fix("p <0.05, NES > 2: <pw>HALLMARK_X</pw></pw y a -> b") == "p <0.05, NES > 2: <pw>HALLMARK_X</pw> y a -> b"
    assert fix("x<y y a <b and c> d") == "x<y y a <b and c> d"

def test_judge_messages_get_their_pathway_aliases_back():
    ids = ["HALLMARK_E2F_TARGETS", "HALLMARK_HYPOXIA"]
    report = JudgeReport(findings=[JudgeFinding(
        section="differences", excerpt=None, message="[P2] aparece como suprimida pero [P1] no.",
        check="consistency", severity="serious",
    )])

    [err] = errors_from_judge(report, {"differences": "Texto."}, ids)

    assert err.message == "HALLMARK_HYPOXIA aparece como suprimida pero HALLMARK_E2F_TARGETS no."
