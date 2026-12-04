import threading
import time

from langchain_core.messages import AIMessage, HumanMessage
from langchain_core.runnables import RunnableLambda

from src.api.models.explanation_models import ExplanationResponse, ModelChoice
from src.explanation.chat_models import ask_model
from src.explanation.checks import check_explanation, errors_from_judge
from src.explanation.dependencies import ExplanationDependencies
from src.explanation.schemas import JudgeFinding, JudgeReport
from src.explanation.service import stream_explanation


class FakeModel:
    def __init__(self, reply=None, parsed=None):
        self._reply = reply
        self._parsed = parsed

    def invoke(self, messages, config=None):
        return self._reply

    def with_structured_output(self, schema, include_raw=True, **kwargs):
        return RunnableLambda(lambda msgs, **kw: {"raw": AIMessage(content="{}"), "parsed": self._parsed})


def sample_facts():
    return {
        "collection": "Hallmark",
        "filters": {"max_significance_value": 0.05, "min_abs_enrichment_score": 0, "direction": "all", "name_query": ""},
        "cell_types": [
            {"name": "Fibroblasts", "significance_source": "padj", "significant_pathways": 2},
            {"name": "Macrophages", "significance_source": "padj", "significant_pathways": 2},
        ],
        "similarity": [
            {"cell_type_a": "Fibroblasts", "cell_type_b": "Macrophages", "concordant_pathways": 1, "opposite_pathways": 1, "jaccard_signed": 0.33, "overlap_signed": 0.5}
        ],
        "pathways": [
            {
                "pathway_id": "HALLMARK_P53_PATHWAY",
                "pattern": "same",
                "cell_types": [
                    {"name": "Fibroblasts", "direction": "enriched", "nes": 1.8, "significance": 0.001},
                    {"name": "Macrophages", "direction": "enriched", "nes": 1.6, "significance": 0.002},
                ],
                "common_genes": ["TP53"],
                "common_gene_count": 1,
                "pct_common_over_union": 50,
            },
            {
                "pathway_id": "HALLMARK_HYPOXIA",
                "pattern": "opposite",
                "cell_types": [
                    {"name": "Fibroblasts", "direction": "enriched", "nes": 1.5, "significance": 0.01},
                    {"name": "Macrophages", "direction": "suppressed", "nes": -1.7, "significance": 0.005},
                ],
                "common_genes": None,
                "common_gene_count": None,
                "pct_common_over_union": None,
            },
        ],
        "recurring_genes": [
            {"gene": "TP53", "cell_type_count": 2, "pathway_count": 3, "appears_in": {"Fibroblasts": ["HALLMARK_P53_PATHWAY"]}}
        ],
        "omitted": {"pathways": 0, "recurring_genes": 0},
    }


def test_ask_model_text_handles_thinking_blocks():
    choice = ModelChoice(provider="gemini", model_id="gemini-flash-latest")
    reply = AIMessage(content=[{"type": "thinking", "thinking": "hmm"}, {"type": "text", "text": "  Texto final  "}])

    out = ask_model(
        choice,
        [HumanMessage("hola")],
        run_name="test",
        create_model=lambda *_: FakeModel(reply=reply),
        timeout_seconds=10,
        deadline=time.monotonic() + 30,
    )
    assert out == "Texto final"


def test_check_explanation_tags_sections_and_ignores_list_numbers():
    facts = sample_facts()
    sections = {
        "summary": "Resumen general sin errores.",
        "similarities": "1. <c>Fibroblasts</c> y <c>Macrophages</c> comparten <pw>HALLMARK_P53_PATHWAY</pw>.",
        "differences": "<pw>HALLMARK_INVENTADA</pw> aparece aquí.\n2. <pw>HALLMARK_HYPOXIA</pw> es opuesta.",
        "common_genes": "Se omite el gen aquí.",  # TP53 not mentioned -> omission in common_genes
    }

    errors = check_explanation(facts, sections)

    # List numbers "1." / "2." must NOT trigger unknown_number
    assert not any(e.check == "unknown_number" for e in errors)

    # Invented pathway is tagged with "differences" and only that tag as excerpt
    invented = [e for e in errors if e.check == "unknown_pathway"]
    assert len(invented) == 1
    assert invented[0].section == "differences"
    assert invented[0].excerpt == "<pw>HALLMARK_INVENTADA</pw>"

    # Omission of TP53 is tagged with "common_genes"
    omissions = [e for e in errors if e.check == "omission"]
    assert any(e.section == "common_genes" and "TP53" in e.message for e in omissions)


def test_errors_from_judge_resolves_actual_section():
    sections = {
        "summary": "Resumen correcto.",
        "similarities": "Afirmación falsa aquí.",
        "differences": "Todo bien.",
        "common_genes": "TP53 presente.",
    }
    report = JudgeReport(
        findings=[
            # Wrong hint ("summary"), must resolve to "similarities"
            JudgeFinding(section="summary", excerpt="Afirmación falsa aquí.", message="No está en los datos.", check="groundedness", severity="critical"),
            # Excerpt not in the text: still reported, with the judge's section and without excerpt
            JudgeFinding(section="differences", excerpt="Frase que no existe.", message="X", check="groundedness", severity="serious"),
            # No excerpt: reported as well
            JudgeFinding(section=None, excerpt=None, message="Y", check="consistency", severity="serious"),
            # Completeness keeps judge's section
            JudgeFinding(section="common_genes", excerpt=None, message="Falta detalle.", check="completeness", severity="minor"),
        ]
    )

    errors = errors_from_judge(report, sections)
    assert [(e.check, e.section, e.severity, e.excerpt) for e in errors] == [
        ("groundedness", "similarities", "critical", "Afirmación falsa aquí."),
        ("groundedness", "differences", "serious", None),
        ("consistency", None, "serious", None),
        ("completeness", "common_genes", "minor", None),
    ]


def test_full_graph_end_to_end_with_fake_models():
    facts = sample_facts()

    def create_model(choice, timeout, max_tokens):
        if choice.model_id == "judge-model":
            return FakeModel(parsed=JudgeReport(findings=[]))
        return FakeModel(reply=AIMessage(content="- HALLMARK_P53_PATHWAY en Fibroblasts y Macrophages.\n- TP53 y HALLMARK_HYPOXIA."))

    deps = ExplanationDependencies(
        generator=ModelChoice(provider="gemini", model_id="gen-model"),
        judge=ModelChoice(provider="gemini", model_id="judge-model"),
        create_model=create_model,
        deadline=time.monotonic() + 30,
        cancelled=threading.Event(),
    )

    events = list(stream_explanation(facts, data_version=1, dependencies=deps))
    final = events[-1]
    assert isinstance(final, ExplanationResponse)
    assert final.verification.verified is True
    assert "- - " not in final.text  # No double bullets
    assert [s.id for s in final.sections] == [
        "summary", "similarities", "differences", "common_genes", "limitations"
    ]
    assert [s.title for s in final.sections] == [
        "Resumen", "Similitudes", "Diferencias", "Genes comunes", "Limitaciones"
    ]
    assert all(s.text and f"## {s.title}\n{s.text}" in final.text for s in final.sections)