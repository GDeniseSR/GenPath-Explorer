import threading
import time
from unittest import mock

import httpx2
import pytest
from fastapi.testclient import TestClient
from langchain_core.exceptions import (
    ModelAPIError,
    ModelAuthenticationError,
    ModelRateLimitError,
)
from langchain_core.messages import AIMessage
from langchain_core.runnables import RunnableLambda

from src.api import explanation as api
from src.api.models.explanation_models import (
    ExplanationCancelled,
    ExplanationFailure,
    ExplanationResponse,
    ExplanationSettings,
    FallbackEvent,
    ModelChoice,
)
from src.app import create_app
from src.app_context import AppContext
from src.database import Database
from src.explanation import config
from src.explanation.cancellation import ExplanationRuns
from src.explanation.dependencies import ExplanationDependencies
from src.explanation.llm_providers import same_provider_fallback_model
from src.explanation.schemas import JudgeReport
from src.explanation.sections import EMPTY_SECTION
from src.explanation.service import stream_explanation
from tests.explanation.graph_test import FakeModel, sample_facts


def _deps(create_model, *, provider="gemini", model_id="g", judge=None, fallback_generators=(), fallback_judges=(), max_corrections=2, deadline_offset=60):
    return ExplanationDependencies(
        generator=ModelChoice(provider=provider, model_id=model_id),
        judge=judge,
        create_model=create_model,
        deadline=time.monotonic() + deadline_offset,
        cancelled=threading.Event(),
        fallback_generators=fallback_generators,
        fallback_judges=fallback_judges,
        max_corrections=max_corrections,
    )


def test_zero_pathways_skips_models_and_fills_deterministically():
    facts = {**sample_facts(), "pathways": [], "recurring_genes": []}
    deps = _deps(lambda *_: pytest.fail("no model should be called"), judge=ModelChoice(provider="gemini", model_id="j"))
    final = list(stream_explanation(facts, 1, deps))[-1]
    assert isinstance(final, ExplanationResponse) and final.verification.verified
    assert not final.verification.judge_used
    assert {s.id: s.text for s in final.sections}["differences"] == EMPTY_SECTION


def test_timeouts_set_time_limit_and_prevent_caching(tmp_path):
    database = Database(tmp_path / "t.sqlite3")
    dataset_id = database.create_dataset("d")
    database.update_preferences({api.SETTINGS_KEY: ExplanationSettings(
        generator=ModelChoice(provider="gemini", model_id="g"),
        judge=ModelChoice(provider="gemini", model_id="j"),
    ).model_dump()})
    client = TestClient(create_app(AppContext(database, gene_annotations=None)))

    class TimeoutModel:
        def __init__(self, is_judge):
            self.is_judge = is_judge

        def invoke(self, msgs, **kw):
            if "Diferencias" in str(msgs[1].content):
                raise httpx2.ReadTimeout("timeout")
            return AIMessage(content="- HALLMARK_P53_PATHWAY en Fibroblasts y Macrophages. TP53.")

        def with_structured_output(self, *a, **kw):
            return RunnableLambda(lambda *_: (_ for _ in ()).throw(httpx2.ReadTimeout("judge timeout")))

    with (
        mock.patch.object(api, "load_for_request", lambda *a, **k: (1, [])),
        mock.patch.object(api, "build_facts", lambda *a, **k: sample_facts()),
        mock.patch.object(api, "get_api_key", lambda p: "k"),
        mock.patch.object(api, "create_chat_model", lambda choice, *_: TimeoutModel(choice.model_id == "j")),
    ):
        body = {"collection": "Hallmark", "cell_types": ["Fibroblasts", "Macrophages"]}
        resp = client.post(f"/api/explanation/{dataset_id}", json=body)
        assert "time_limit" in resp.text
        assert '"sections_filled_by_code":["differences"]' in resp.text and '"judge_timed_out":true' in resp.text
        assert client.post(f"/api/explanation/{dataset_id}/cached", json=body).json() == {"explanation": None}


def test_evaluate_keeps_judged_best_when_correction_judge_times_out():
    judge_calls = 0

    class Model:
        def __init__(self, is_judge):
            self.is_judge = is_judge

        def invoke(self, msgs, **kw):
            if any("errores" in str(m.content).lower() for m in msgs):
                return AIMessage(content="[[similarities]]\n\n[[differences]]\nHALLMARK_HYPOXIA\n[[common_genes]]\n\n[[summary]]\n")
            return AIMessage(content="- HALLMARK_P53_PATHWAY <pw>HALLMARK_INVENTADA</pw> TP53 HALLMARK_HYPOXIA")

        def with_structured_output(self, *a, **kw):
            def run(_):
                nonlocal judge_calls
                judge_calls += 1
                if judge_calls == 2:
                    raise httpx2.ReadTimeout("timeout")
                return {"raw": AIMessage(content="{}"), "parsed": JudgeReport(findings=[])}
            return RunnableLambda(run)

    deps = _deps(
        lambda choice, *_: Model(choice.model_id == "j"),
        judge=ModelChoice(provider="gemini", model_id="j"),
        max_corrections=1,
    )
    final = list(stream_explanation(sample_facts(), 1, deps))[-1]
    assert isinstance(final, ExplanationResponse)
    assert final.verification.judge_used and not final.verification.verified
    assert "HALLMARK_INVENTADA" in final.text


def test_by_section_fallback_preserves_body_and_too_large_skips_groq():
    seen = []

    class PartialModel:
        def __init__(self, choice):
            self.choice = choice

        def invoke(self, msgs, **kw):
            seen.append((self.choice.model_id, str(msgs[1].content)[:25]))
            if self.choice.model_id == "primary" and "Secciones ya escritas" in str(msgs[1].content):
                raise ModelRateLimitError("429")
            return AIMessage(content="- HALLMARK_P53_PATHWAY Fibroblasts Macrophages TP53 HALLMARK_HYPOXIA.")

    deps = _deps(
        lambda choice, *_: PartialModel(choice),
        model_id="primary",
        fallback_generators=(ModelChoice(provider="gemini", model_id="fb"),),
    )
    with mock.patch.object(config, "MAX_TRANSIENT_RETRIES", 0):
        events = list(stream_explanation(sample_facts(), 1, deps))

    fb = [e for e in events if isinstance(e, FallbackEvent)]
    assert len(fb) == 1 and fb[0].section == "summary"
    assert [m for m, _ in seen].count("fb") == 1  # Only summary was re-run on fallback.
    assert isinstance(events[-1], ExplanationResponse)

    # Groq too_large skips same-provider groq fallback and goes straight to gemini.
    providers_called = []
    class TooLargeGroq:
        def __init__(self, choice):
            providers_called.append(choice.provider)
            self.choice = choice

        def invoke(self, msgs, **kw):
            if self.choice.provider == "groq":
                raise ModelRateLimitError("Request too large: reduce your message size")
            return AIMessage(content="- HALLMARK_P53_PATHWAY Fibroblasts Macrophages TP53 HALLMARK_HYPOXIA.")

    deps_tl = _deps(
        lambda choice, *_: TooLargeGroq(choice),
        provider="groq", model_id="openai/gpt-oss-120b",
        fallback_generators=(
            ModelChoice(provider="groq", model_id="openai/gpt-oss-20b"),
            ModelChoice(provider="gemini", model_id="gemini-flash-lite-latest"),
        ),
    )
    events_tl = list(stream_explanation(sample_facts(), 1, deps_tl))
    assert "groq" in providers_called and providers_called.count("groq") == 1
    assert isinstance(events_tl[-1], ExplanationResponse)


def test_failures_judge_error_modes_and_cancellation():
    # Non-retryable generator auth failure with partial body returns ExplanationFailure(partial!=None).
    class AuthFailSummary:
        def invoke(self, msgs, **kw):
            if "Secciones ya escritas" in str(msgs[1].content):
                raise ModelAuthenticationError("401")
            return AIMessage(content="- HALLMARK_P53_PATHWAY")

    final = list(stream_explanation(sample_facts(), 1, _deps(lambda *_: AuthFailSummary())))[-1]
    assert isinstance(final, ExplanationFailure) and final.error.kind == "auth" and final.partial is not None

    class JudgeFail:
        def __init__(self, exc):
            self.exc = exc
        def invoke(self, msgs, **kw):
            return AIMessage(content="- HALLMARK_P53_PATHWAY Fibroblasts Macrophages TP53 HALLMARK_HYPOXIA.")
        def with_structured_output(self, *a, **kw):
            def fail(*_):
                raise self.exc
            return RunnableLambda(fail)

    # Judge unavailable turns judge off silently; judge auth reports ExplanationFailure.
    for exc, expected_cls in [(ModelAPIError("500"), ExplanationResponse), (ModelAuthenticationError("401"), ExplanationFailure)]:
        with mock.patch.object(config, "MAX_TRANSIENT_RETRIES", 0):
            out = list(stream_explanation(sample_facts(), 1, _deps(
                lambda *_, e=exc: JudgeFail(e), judge=ModelChoice(provider="gemini", model_id="j")
            )))[-1]
        assert isinstance(out, expected_cls)

    # Cancellation: new run cancels prior signal; cancelled run yields ExplanationCancelled.
    runs = ExplanationRuns()
    s1, s2 = runs.start(1), runs.start(1)
    assert s1.is_set() and not s2.is_set()
    deps = _deps(lambda *_: FakeModel(reply=AIMessage(content="ok")))
    deps.cancelled.set()
    assert isinstance(list(stream_explanation(sample_facts(), 1, deps))[-1], ExplanationCancelled)


def test_fallback_choices_and_settings_validation(tmp_path):
    assert same_provider_fallback_model("gemini", "gemini-flash-latest") == "gemini-flash-lite-latest"
    assert same_provider_fallback_model("gemini", "gemini-flash-lite-latest") is None
    assert same_provider_fallback_model("groq", "openai/gpt-oss-120b") == "openai/gpt-oss-20b"

    with mock.patch.object(api, "is_api_key_set", return_value=False):
        assert len(api._fallback_choices(ModelChoice(provider="gemini", model_id="gemini-flash-latest"), "generator", True)) == 1
    with mock.patch.object(api, "is_api_key_set", return_value=True):
        assert len(api._fallback_choices(ModelChoice(provider="gemini", model_id="gemini-flash-latest"), "generator", True)) == 2

    db = Database(tmp_path / "s.sqlite3")
    ctx = AppContext(db, gene_annotations=None)
    ctx.models_cache["gemini"] = [{"id": "gemini-flash-lite-latest", "name": "Lite", "advanced": False}]
    client = TestClient(create_app(ctx))

    bad = client.put("/api/explanation/settings", json={"generator": {"provider": "gemini", "model_id": "missing"}, "use_judge": False})
    assert bad.status_code == 422
    ok = client.put("/api/explanation/settings", json={"use_judge": False})  # Unchanged generator skips model lookup.
    assert ok.status_code == 200