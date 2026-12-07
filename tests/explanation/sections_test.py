import pytest
from langchain_core.messages import AIMessage

from src.api.models.explanation_models import ExplanationResponse
from src.explanation.chat_models import InvalidOutputError
from src.explanation.section_writer import read_marked_sections, strip_leading_titles
from src.explanation.sections import (
    complete_sections,
    describe_for_judge,
    limitations_text,
    render_text,
    restore_pathway_aliases,
)
from src.explanation.tags import strip_tags
from src.pathway_names import prettify_pathways, pretty_pathway
from tests.explanation.graph_test import sample_facts

MARKED = (
    "Aquí va:\n[[similarities]]\n# Similitudes\n\n## Otro\n- uno\n### Subtítulo\n- dos\n\n"
    "[[differences]]\n- tres\n[[common_genes]]\n\n[[summary]]\n## Resumen\nTexto.\n"
)


def test_parser_reads_markers_and_removes_leading_h1_and_h2_only():
    assert read_marked_sections(MARKED) == {
        "similarities": "- uno\n### Subtítulo\n- dos",  # H3 and the list are kept.
        "differences": "- tres",
        "common_genes": "",  # Empty: nothing to write.
        "summary": "Texto.",
    }
    assert strip_leading_titles("## A\n\n# B\ntexto\n## C") == "texto\n## C"  # Only the leading ones.
    assert strip_leading_titles("#hashtag y ### H3") == "#hashtag y ### H3"


@pytest.mark.parametrize("missing", ["similarities", "differences", "common_genes", "summary"])
def test_parser_rejects_missing_or_repeated_markers(missing):
    with pytest.raises(InvalidOutputError):
        read_marked_sections(MARKED.replace(f"[[{missing}]]", ""))
    with pytest.raises(InvalidOutputError):
        read_marked_sections(MARKED + "[[summary]]\notra vez")


def test_render_text_adds_the_titles_to_written_and_code_filled_sections():
    facts = sample_facts()
    sections = complete_sections(facts, {"similarities": "- cuerpo"})
    text = render_text(facts, sections, include_limitations=False)

    assert text.startswith("## Resumen\n")
    assert "## Similitudes\n- cuerpo" in text
    assert "## Diferencias\n- " in text  # Filled by code.
    assert not any(body.lstrip().startswith("#") for body in sections.values())

    full = render_text(facts, sections, include_limitations=True)
    assert f"## Limitaciones\n{limitations_text(facts)}" in full


@pytest.mark.parametrize(
    ("pathway_id", "expected"),
    [
        ("HALLMARK_INTERFERON_ALPHA_RESPONSE", "Interferon alpha response"),
        ("HALLMARK_TNFA_SIGNALING_VIA_NFKB", "TNFA signaling via NFKB"),
        ("HALLMARK_MTORC1_SIGNALING", "mTORC1 signaling"),
        ("HALLMARK_P53_PATHWAY", "p53 pathway"),
        ("WP_UP_PI3K_AKT_MTOR", "UP PI3K AKT mTOR"),
        ("hallmark_x", "Hallmark x"),  # The prefix is case sensitive, as in the frontend.
    ],
)
def test_pretty_pathway_matches_the_frontend(pathway_id, expected):
    assert pretty_pathway(pathway_id) == expected


def test_prettify_replaces_only_exact_ids_longest_first():
    ids = ["HALLMARK_E2F_TARGETS", "HALLMARK_E2F_TARGETS_EXTRA"]
    text = "**HALLMARK_E2F_TARGETS_EXTRA**, HALLMARK_E2F_TARGETS y HALLMARK_E2F_TARGETS_OTRA."
    assert prettify_pathways(text, ids) == "**E2F targets extra**, E2F targets y HALLMARK_E2F_TARGETS_OTRA."
    assert prettify_pathways("HALLMARK_X", []) == "HALLMARK_X"


def test_final_text_and_excerpts_are_readable_but_checks_saw_raw_ids():
    import threading
    import time

    from src.api.models.explanation_models import ModelChoice
    from src.explanation.dependencies import ExplanationDependencies
    from src.explanation.service import stream_explanation

    class Model:
        def invoke(self, messages, config=None):
            return AIMessage(content="- HALLMARK_P53_PATHWAY, HALLMARK_HYPOXIA y TP53. El gen <g>ZZZ9</g>.")

    deps = ExplanationDependencies(
        generator=ModelChoice(provider="gemini", model_id="g"),
        judge=None,
        create_model=lambda *_: Model(),
        deadline=time.monotonic() + 30,
        cancelled=threading.Event(),
        max_corrections=0,
    )
    final = list(stream_explanation(sample_facts(), 1, deps))[-1]

    assert isinstance(final, ExplanationResponse)
    assert "HALLMARK_" not in strip_tags(final.text)
    assert '<pw id="HALLMARK_P53_PATHWAY">p53 pathway</pw>' in final.text
    errors = [e for e in final.verification.errors if e.check == "unknown_gene"]
    assert errors  # Found with the raw ids...
    by_id = {s.id: s for s in final.sections}
    assert all(
        "HALLMARK_" not in e.excerpt
        and e.excerpt in final.text
        and e.excerpt in by_id[e.section].text
        for e in errors
    )  # ...shown readable and present in both text and its section.
    assert final.facts["pathways"][0]["pathway_id"] == "HALLMARK_P53_PATHWAY"
    

def test_judge_facts_keep_full_names_except_in_recurring_genes():
    facts = sample_facts()
    facts["recurring_genes"][0]["appears_in"] = {"Fibroblasts": ["HALLMARK_P53_PATHWAY", "HALLMARK_HYPOXIA"]}

    lines = describe_for_judge(facts)
    text = "\n".join(lines)
    [legend] = [line for line in lines if line.startswith("Alias de rutas")]
    [recurring] = [line for line in lines if line.startswith("TP53: aparece")]

    assert "[P1] = HALLMARK_P53_PATHWAY" in legend and "[P2] = HALLMARK_HYPOXIA" in legend
    assert "en Fibroblasts: [P1], [P2]" in recurring  # Aliases only here...
    assert "HALLMARK_" not in recurring
    # ...and full names everywhere else: its pathway line, the common genes line (only P53 has one), the legend.
    assert text.count("HALLMARK_P53_PATHWAY") == 3
    assert text.count("HALLMARK_HYPOXIA") == 2
    assert "<" not in text  # No tags.


def test_judge_facts_lose_no_pathway_gene_or_cell_type():
    facts = sample_facts()
    text = "\n".join(describe_for_judge(facts))

    for pathway in facts["pathways"]:
        assert pathway["pathway_id"] in text
        for entry in pathway["cell_types"]:
            assert entry["name"] in text
    assert "TP53" in text


def test_restore_pathway_aliases_uses_the_order_of_the_facts():
    ids = ["HALLMARK_P53_PATHWAY", "HALLMARK_HYPOXIA"]

    assert restore_pathway_aliases("[P2] contradice a [P1]; [P9] no existe.", ids) == (
        "HALLMARK_HYPOXIA contradice a HALLMARK_P53_PATHWAY; [P9] no existe."
    )
