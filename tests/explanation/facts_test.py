from unittest import mock

from src.analysis import CellType
from src.explanation import config
from src.explanation.facts import (
    build_facts,
    is_recurring_gene,
    round_nes,
    round_percent,
    round_significance,
    round_similarity,
    select_patterns,
)
from src.filters import AnalysisFilters


def _row(pathway_id, cell_type, nes, padj=0.01, genes=(), significant=True, sig_source="padj"):
    return {
        "file_id": 1,
        "cell_type": cell_type,
        "significance_source": sig_source,
        "pathway_id": pathway_id,
        "size": 50,
        "es": nes / 2,
        "nes": nes,
        "pvalue": padj,
        "padj": padj if sig_source == "padj" else None,
        "qvalue": None,
        "rank": 1,
        "genes": list(genes),
        "significance": padj,
        "significant": significant,
        "n_genes": len(genes),
    }


def _ct(name, rows, sig_source="padj"):
    return CellType(name=name, file_id=1, filename=f"{name}.csv", significance_source=sig_source, rows={r["pathway_id"]: r for r in rows})


def _pat(pathway_id, pattern, entries):
    return {
        "pathway_id": pathway_id,
        "pattern": pattern,
        "mean_abs_nes": sum(abs(nes) for _, nes in entries) / len(entries),
        "cell_types": [{"cell_type": n, "nes": nes, "significance": 0.01} for n, nes in entries],
    }

def test_rounding_and_recurring_gene_threshold():
    assert round_nes(1.236) == 1.24
    assert round_similarity(None) is None and round_similarity(0.156) == 0.16
    assert round_significance(0.000136) == 0.00014
    assert round_percent(None) is None and round_percent(12.5) == 13 and round_percent(12.4) == 12

    assert is_recurring_gene({"pathway_count": 3, "cell_type_count": 2})
    assert not is_recurring_gene({"pathway_count": 2, "cell_type_count": 2})
    assert not is_recurring_gene({"pathway_count": 3, "cell_type_count": 1})


def test_select_patterns_caps_takes_turns_and_sorts_for_display():
    patterns = [
        _pat("PW_OPP", "opposite", [("TypeB", 1.5), ("TypeA", -1.5)]),
        _pat("PW_MIX", "mixed", [("TypeA", 1.2), ("TypeB", 1.1), ("TypeC", -1.0)]),
        _pat("PW_SAME_DN", "same", [("TypeA", -2.0), ("TypeB", -2.0)]),
        _pat("PW_SAME_UP", "same", [("TypeB", 1.5), ("TypeC", 1.5)]),
        _pat("PW_SPEC_B1", "specific", [("TypeB", 3.0)]),
        _pat("PW_SPEC_B2", "specific", [("TypeB", 2.5)]),
        _pat("PW_SPEC_A1", "specific", [("TypeA", 2.0)]),
    ]

    with mock.patch.object(config, "MAX_PATHWAYS", 5):
        selected = select_patterns(patterns, cell_type_names=["TypeA", "TypeB", "TypeC"])

    assert [p["pathway_id"] for p in selected] == [
        "PW_SAME_UP", "PW_SAME_DN", "PW_OPP", "PW_MIX", "PW_SPEC_B1"
    ]


def test_build_facts_caps_common_genes_and_tracks_omitted_pathways():
    # G0..G6 shared across PW1/PW2; G0 and G1 also in PW3 (TypeA only); G0 also in PW_OMIT.
    # PW_OMIT is a weaker specific pathway capped out when MAX_PATHWAYS=3.
    shared = ["G0", "G1", "G2", "G3", "G4", "G5", "G6"]
    ct_a = _ct("TypeA", [
        _row("PW1", "TypeA", 2.0, genes=shared),
        _row("PW2", "TypeA", 1.8, genes=shared),
        _row("PW3", "TypeA", 1.5, genes=["G0", "G1", "G7"]),
        _row("PW_OMIT", "TypeA", 1.1, genes=["G0"]),
    ], sig_source="pvalue")
    ct_b = _ct("TypeB", [
        _row("PW1", "TypeB", 1.9, genes=shared),
        _row("PW2", "TypeB", -1.7, genes=shared),
        _row("PW3", "TypeB", 1.4, genes=["G9"], significant=False),
    ])

    filters = AnalysisFilters(collection="Hallmark", cell_types=["TypeA", "TypeB"])
    with mock.patch.object(config, "MAX_PATHWAYS", 3):
        facts = build_facts(filters, [ct_a, ct_b])

    assert facts["omitted"] == {"pathways": 1, "recurring_genes": 0}
    assert facts["cell_types"][0]["significance_source"] == "pvalue"

    by_id = {p["pathway_id"]: p for p in facts["pathways"]}
    assert len(by_id["PW1"]["common_genes"]) == config.MAX_COMMON_GENES
    assert by_id["PW1"]["common_gene_count"] == 7
    assert by_id["PW1"]["common_genes"][:2] == ["G0", "G1"]  # Highest recurring rank first.
    assert by_id["PW3"]["common_genes"] is None  # Significant in TypeA only.

    g0 = next(g for g in facts["recurring_genes"] if g["gene"] == "G0")
    assert g0["pathway_count"] == 4  # Counts PW_OMIT too.
    assert g0["appears_in"] == {"TypeA": ["PW1", "PW2", "PW3"], "TypeB": ["PW1", "PW2"]}