import pytest
from langchain_core.messages import AIMessage

from src.api.models.explanation_models import ExplanationResponse
from src.explanation.chat_models import InvalidOutputError
from src.explanation.pathway_names import prettify_pathways, pretty_pathway
from src.explanation.section_writer import read_marked_sections, strip_leading_titles
from src.explanation.sections import complete_sections, limitations_text, render_text
from src.explanation.tags import strip_tags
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
    