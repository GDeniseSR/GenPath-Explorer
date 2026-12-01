import threading
import time
from unittest import mock

from graph_test import sample_facts
from langchain_core.messages import AIMessage
from langchain_core.runnables import RunnableLambda

from src.api.models.explanation_models import (
    ExplanationResponse,
    ModelChoice,
    ProgressEvent,
)
from src.explanation import config
from src.explanation.dependencies import ExplanationDependencies
from src.explanation.schemas import FullExplanationDraft, JudgeReport
from src.explanation.service import stream_explanation

GOOD = ["- HALLMARK_P53_PATHWAY en Fibroblasts y Macrophages.", "- TP53 y HALLMARK_HYPOXIA."]


def draft(bad=0):
    differences = [f"HALLMARK_INVENTADA_{'X' * i}" for i in range(bad)] or ["HALLMARK_HYPOXIA"]
    return FullExplanationDraft(
        similarities=GOOD[:1], differences=differences, common_genes=["TP53"], summary=["Resumen."]
    )


class Model:
    def __init__(self, replies, calls):
        self.replies, self.calls = replies, calls

    def invoke(self, messages, config=None):
        return AIMessage(content="- HALLMARK_P53_PATHWAY, HALLMARK_HYPOXIA y TP53.")

    def with_structured_output(self, schema, include_raw=True, **kwargs):
        def run(msgs, **kw):
            if schema is JudgeReport:
                return {"raw": AIMessage(content="{}"), "parsed": JudgeReport(findings=[])}
            self.calls.append(msgs)
            reply = self.replies[min(len(self.calls), len(self.replies)) - 1]
            return {"raw": AIMessage(content="{}"), "parsed": reply}
        return RunnableLambda(run)


def run(replies, max_corrections=2, provider="groq"):
    calls = []
    deps = ExplanationDependencies(
        generator=ModelChoice(provider=provider, model_id="g"),
        judge=None,
        create_model=lambda *_: Model(replies, calls),
        deadline=time.monotonic() + 60,
        cancelled=threading.Event(),
        max_corrections=max_corrections,
    )
    with mock.patch.object(config, "RETRY_WAIT_SECONDS", 0.01):
        events = list(stream_explanation(sample_facts(), 1, deps))
    return events, calls


def corrections(events):
    return [e.correction for e in events if isinstance(e, ProgressEvent) and e.step == "correcting"]


def test_correction_fixes_critical_error():
    events, calls = run([draft(bad=1), draft()])
    final = events[-1]
    assert isinstance(final, ExplanationResponse)
    assert final.verification.verified and final.verification.corrections_used == 1
    assert corrections(events) == [1]
    assert "HALLMARK_INVENTADA" not in final.text
    # The correction call received the error and the previous text.
    sent = "\n".join(str(m.content) for m in calls[1])
    assert "HALLMARK_INVENTADA" in sent and "crítico" in sent


def test_corrections_are_limited_and_unverified():
    events, _ = run([draft(bad=1)])
    final = events[-1]
    assert corrections(events) == [1, 2] and final.verification.corrections_used == 2
    assert not final.verification.verified
    events, _ = run([draft(bad=1)], max_corrections=1)
    assert corrections(events) == [1]
    events, _ = run([draft(bad=1)], max_corrections=0)
    assert corrections(events) == []


def test_best_attempt_is_kept_when_a_correction_is_worse_or_fails():
    # Attempt 1: one critical error. Correction 1: three. Correction 2: invalid output.
    events, _ = run([draft(bad=1), draft(bad=3), None])
    final = events[-1]
    assert isinstance(final, ExplanationResponse)
    assert final.text.count("HALLMARK_INVENTADA") == 1
    assert final.verification.corrections_used == 1  # The worse one was applied but not kept; the failed one not counted.
    assert not final.verification.verified


def test_only_sections_with_errors_are_rewritten():
    only_differences = FullExplanationDraft(
        similarities=[], differences=["HALLMARK_HYPOXIA"], common_genes=[], summary=[]
    )
    events, calls = run([draft(bad=1), only_differences])
    final = events[-1]
    assert final.verification.verified and final.verification.corrections_used == 1
    # The sections that were not returned keep their text.
    assert "HALLMARK_P53_PATHWAY en Fibroblasts" in final.text and "Resumen." in final.text
    sent = "\n".join(str(m.content) for m in calls[1])
    assert "que debes reescribir: differences." in sent


def test_coverage_error_includes_sections_with_minor_omissions():
    from src.api.models.explanation_models import ExplanationError
    from src.explanation.prompts import correction_messages

    def error(severity, section, message):
        return ExplanationError(severity=severity, check="omission", message=message, excerpt=None, section=section)

    errors = [
        error("serious", "common_genes", "No se menciona el gen TP53."),
        error("minor", "differences", "No se menciona la ruta X."),
        error("serious", None, "Solo se mencionan 1 de 3 datos relevantes."),
    ]
    sent = correction_messages(sample_facts(), {"differences": "a", "common_genes": "b"}, errors)[1].content
    assert "reescribir: differences, common_genes." in sent


def test_correction_prompt_only_has_data_of_sections_to_fix():
    sent = correction_prompt_for_differences()
    assert "### Diferencias" in sent and "HALLMARK_HYPOXIA (sentido opuesto)" in sent
    assert "### Similitudes" not in sent and "### Genes comunes" not in sent
    assert "Mismo sentido, enriquecida" not in sent  # Data of similarities.
    assert "### Resumen (datos generales)" in sent


def correction_prompt_for_differences():
    from src.api.models.explanation_models import ExplanationError
    from src.explanation.prompts import correction_messages

    errors = [ExplanationError(severity="critical", check="unknown_pathway", message="X",
                               excerpt="HALLMARK_INVENTADA", section="differences")]
    written = {"similarities": "S", "differences": "D", "common_genes": "G", "summary": "R"}
    return correction_messages(sample_facts(), written, errors)[1].content