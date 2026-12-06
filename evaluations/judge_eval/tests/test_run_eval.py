"""Tests of the judge evaluation with a synthetic dataset and a stub judge (no model, no API)."""

import json
import uuid
from pathlib import Path
from typing import Any

import pytest
from langchain_core.language_models import BaseChatModel
from langchain_core.messages import AIMessage
from langchain_core.outputs import ChatGeneration, LLMResult
from langchain_core.runnables import RunnableLambda

from evaluations.judge_eval.build_dataset.models import Catalog, DatasetError, TargetRef
from evaluations.judge_eval.build_dataset.workspace import Workspace, load_model, write_json
from evaluations.judge_eval.run_eval import judge_run
from evaluations.judge_eval.run_eval.cases import EvalCase, prepare
from evaluations.judge_eval.run_eval.cli import main
from evaluations.judge_eval.run_eval.judge_run import (
    CallSettings,
    Checkpoint,
    Meter,
    call_judge,
    parse_model,
    run_judges,
)
from evaluations.judge_eval.run_eval.matching import (
    excerpts_overlap,
    match_errors,
    mentions,
    pair_score,
    wilson,
)
from evaluations.judge_eval.run_eval.report import build_results, finding_key, render_markdown
from evaluations.judge_eval.tests.test_detector_dataset import CATALOG_PATH, make_golden
from src.api.models.explanation_models import ExplanationError, ModelChoice
from src.explanation.chat_models import ModelCallError
from src.explanation.schemas import JudgeFinding, JudgeReport

CHOICE = ModelChoice(provider="gemini", model_id="fake-judge")


def error(check: str, section: str | None, excerpt: str | None = None, message: str = "m", severity: str = "critical"):
    return ExplanationError(severity=severity, check=check, message=message, excerpt=excerpt, section=section)


def expected(error_type="inverted_direction", severity="critical", check="groundedness", section="differences",
             excerpt: str | None = "suprimida en NK", targets=(), accepted=("groundedness", "consistency"), diff_hunk="",
             detector="judge", entity=None) -> DatasetError:
    return DatasetError(
        error_id="e1", error_type=error_type, severity=severity, check=check, accepted_checks=list(accepted),
        detector=detector, section=section, excerpt=excerpt, message="x", entity=entity,
        targets=[TargetRef(kind="pathway", name=t) for t in targets], diff_hunk=diff_hunk,
    )


SECTIONS = {
    "summary": "Resumen.",
    "similarities": "Uno. Dos con <pw>HALLMARK_A</pw> igual.",
    "differences": "La ruta <pw>HALLMARK_B</pw> aparece suprimida en <c>NK</c> y enriquecida en otra. Fin.",
    "common_genes": "Genes.",
}


# ------------------------------------------------------------------ matching


def test_mentions_accepts_id_or_readable_name():
    assert mentions("HALLMARK_INTERFERON_ALPHA_RESPONSE", "Falta la ruta Interferon alpha response")
    assert mentions("HALLMARK_E2F_TARGETS", "No se menciona la ruta HALLMARK_E2F_TARGETS.")
    assert mentions("MYC", "No se menciona el gen MYC.")
    assert not mentions("HALLMARK_E2F_TARGETS", "No se menciona la ruta HALLMARK_E2F_TARGETS_V2.")


def test_excerpt_overlap_ignores_tags_and_uses_the_changed_sentence():
    exp = expected(excerpt="suprimida en <c>NK</c>", diff_hunk="La ruta <pw>HALLMARK_B</pw> aparece suprimida en <c>NK</c> y enriquecida en otra.")
    text = SECTIONS["differences"]
    assert excerpts_overlap(text, exp, "suprimida en NK")
    assert excerpts_overlap(text, exp, "La ruta HALLMARK_B aparece")  # elsewhere in the same changed sentence
    assert not excerpts_overlap(text, exp, "Fin.")


def test_pair_needs_section_check_and_overlap():
    exp = expected()
    ok = error("groundedness", "differences", "suprimida en <c>NK</c>")
    assert pair_score(SECTIONS, exp, ok) == 3
    assert pair_score(SECTIONS, exp, error("groundedness", "summary", "suprimida en <c>NK</c>")) == 0
    assert pair_score(SECTIONS, exp, error("completeness", "differences")) == 0
    assert pair_score(SECTIONS, exp, error("groundedness", "differences", "Fin.")) == 0
    assert pair_score(SECTIONS, exp, error("groundedness", "differences", None)) == 1  # not localized: loose


def test_omission_needs_the_name_and_coverage_does_not():
    omission = expected("serious_pathway_omission", "serious", "omission", "similarities", None, ["HALLMARK_A"], ["omission"], detector="code")
    assert pair_score(SECTIONS, omission, error("omission", "similarities", None, "No se menciona la ruta HALLMARK_A.")) == 2
    assert pair_score(SECTIONS, omission, error("omission", "similarities", None, "No se menciona la ruta HALLMARK_Z.")) == 0
    coverage = expected("coverage_below_threshold", "serious", "omission", None, None, ["HALLMARK_A", "HALLMARK_B"], ["omission"], detector="code")
    assert pair_score(SECTIONS, coverage, error("omission", None, None, "Solo se mencionan 5 de 7 datos relevantes.")) == 1
    assert pair_score(SECTIONS, coverage, error("omission", "similarities", None, "No se menciona la ruta HALLMARK_A.")) == 0


def test_matching_is_one_to_one_and_prefers_the_pointing_finding():
    first = expected(excerpt="suprimida en <c>NK</c>")
    second = first.model_copy(update={"error_id": "e2", "excerpt": "Fin."})
    loose = error("consistency", "differences", None, "vago")
    pointing = error("groundedness", "differences", "suprimida en NK")
    matching = match_errors(SECTIONS, [first, second], [loose, pointing])
    assert matching.pairs == {0: 1, 1: 0}  # the pointing finding goes to the error it quotes; the loose one takes the other
    assert matching.extra == []

    single = match_errors(SECTIONS, [first], [loose, pointing])
    assert single.pairs == {0: 1} and single.extra == [0]


def test_wilson():
    low, high = wilson(9, 10)
    assert 0.55 < low < 0.60 and 0.97 < high < 0.99
    assert wilson(0, 0) is None
    assert wilson(5, 5)[1] == 1.0


# ------------------------------------------------------------------ a synthetic dataset


@pytest.fixture(scope="module")
def catalog() -> Catalog:
    return load_model(CATALOG_PATH, Catalog)


@pytest.fixture(scope="module")
def world():
    """A golden base, one perturbed text with a code error and a judge error, and the judge answers for them."""

    base = make_golden("medium_1", same=6, opposite=3, mixed=2, specific=4, genes=7)
    sections = dict(base.sections)
    first_line = sections["similarities"].splitlines()[1]
    changed = first_line.rstrip(".") + " y un NES 9,99."
    sections["similarities"] = sections["similarities"].replace(first_line, changed)
    diff_line = sections["differences"].splitlines()[0]
    inverted = diff_line.replace("enriquecida", "suprimida", 1)
    assert inverted != diff_line
    sections["differences"] = sections["differences"].replace(diff_line, inverted)

    errors = (
        expected("fabricated_number", "critical", "unknown_number", "similarities", "NES 9,99", accepted=["unknown_number"],
                 diff_hunk=changed, detector="code"),
        expected("inverted_direction", "critical", "groundedness", "differences", "suprimida", diff_hunk=inverted)
        .model_copy(update={"error_id": "e2"}),
    )
    perturbed = EvalCase("guide_01", base.base_id, "perturbed", "medium", base.typed_facts(), sections, errors)
    golden = EvalCase(base.base_id, base.base_id, "golden", "medium", base.typed_facts(), base.sections, ())
    return perturbed, golden, inverted


def test_prepare_mirrors_the_pipeline(world):
    perturbed, golden, _ = world
    assert prepare(golden).code_errors == []
    codes = prepare(perturbed).code_errors
    assert [(e.check, e.section) for e in codes] == [("unknown_number", "similarities")]
    assert "9,99" in prepare(perturbed).messages[-1].content and "<pw>" not in prepare(perturbed).messages[-1].content


def test_end_to_end_with_stub_judge(world, catalog, tmp_path):
    perturbed, golden, inverted = world
    quote = inverted.replace("<pw>", "").replace("</pw>", "").replace("<c>", "").replace("</c>", "")
    finds_it = JudgeReport(findings=[
        JudgeFinding(section="differences", excerpt=quote[:60], message="Dirección invertida", check="groundedness", severity="critical"),
        JudgeFinding(section="summary", excerpt=None, message="Sobra algo", check="completeness", severity="minor"),
    ])
    misses = JudgeReport(findings=[])
    flags_golden = JudgeReport(findings=[
        JudgeFinding(section="summary", excerpt=None, message="Falta un dato", check="completeness", severity="minor"),
    ])
    cases = [perturbed, golden]
    prepared = {c.case_id: prepare(c) for c in cases}
    checkpoint = Checkpoint(tmp_path / "runs.jsonl")
    outcomes = iter([finds_it, misses])

    def ask(choice, messages, **kwargs):
        return next(outcomes) if "9,99" in messages[-1].content else flags_golden

    # run 1: the judge finds the inverted direction; run 2: it does not.
    for run in (1, 2):
        for case in cases:
            checkpoint.add(call_judge(CHOICE, case, prepared[case.case_id], run, CallSettings(ask=ask, retry_wait_seconds=0)))
    assert all(record.ok for record in checkpoint.records.values())

    results = build_results(cases, prepared, list(checkpoint.records.values()), catalog, 2, {})
    model = results["models"]["gemini/fake-judge"]
    critical = model["recall"]["acceptance"]["critical"]["strict"]
    # The number error is found by the code in both runs; the direction error by the judge in one of two.
    assert critical["n"] == 2 and critical["mean"] == pytest.approx(0.75)
    assert critical["found_in"] == {"1/2": 1, "2/2": 1}
    rows = {row["error_type"]: row for row in model["by_type"]}
    assert rows["fabricated_number"]["code"] == 1 and rows["fabricated_number"]["judge"] is None
    assert rows["inverted_direction"]["code"] is None and rows["inverted_direction"]["judge"] == pytest.approx(0.5)
    # The completeness finding on the perturbed text is extra, not a miss. One per run that had it.
    assert model["extras"]["judge_per_text_run"] == pytest.approx(0.5)
    # Golden base flagged in both runs by the same finding; nothing adjudicated yet.
    assert model["golden"]["flagged_raw"] == 1.0 and model["golden"]["flagged"] == 1.0
    assert model["golden"]["blocking_raw"] == 0.0 and model["golden"]["adjudicated"] is False
    assert model["golden"]["unique_findings"] == 1

    golden_finding = checkpoint.records[("gemini/fake-judge", golden.case_id, 1)].judge_errors[0]
    key = finding_key(golden.case_id, golden_finding)
    adjudicated = build_results(cases, prepared, list(checkpoint.records.values()), catalog, 2, {key: {"verdict": "real_error"}})
    assert adjudicated["models"]["gemini/fake-judge"]["golden"]["flagged"] == 0.0
    assert adjudicated["models"]["gemini/fake-judge"]["golden"]["adjudicated"] is True
    assert "Judge evaluation report" in render_markdown(results)


def test_checkpoint_resumes_and_retries_failures(world, tmp_path):
    perturbed, golden, _ = world
    path = tmp_path / "runs.jsonl"
    flaky = iter([ModelCallError("rate_limit", CHOICE), ModelCallError("timeout", CHOICE), JudgeReport(findings=[])])
    calls = []

    def ask(choice, messages, **kwargs):
        calls.append(1)
        outcome = next(flaky, JudgeReport(findings=[]))
        if isinstance(outcome, Exception):
            raise outcome
        return outcome

    settings = CallSettings(ask=ask, retries=1, retry_wait_seconds=0)
    made = run_judges([perturbed, golden], [CHOICE], 1, Checkpoint(path), settings)
    # perturbed: rate_limit then retried (ok? the next outcome is a timeout: not retried) -> failed; golden: ok.
    assert sorted(r.status for r in made) == ["ok", "timeout"]
    assert len(calls) == 3  # the rate limit was retried once

    again = run_judges([perturbed, golden], [CHOICE], 1, Checkpoint(path), settings)
    assert [r.case_id for r in again] == [perturbed.case_id] and again[0].ok  # only the failed one is retried
    assert run_judges([perturbed, golden], [CHOICE], 1, Checkpoint(path), settings) == []
    assert len(path.read_text().splitlines()) == 3  # append-only: nothing rewritten


class FakeModel(BaseChatModel):
    """Answers like a structured-output model, so that the real ask_model runs."""

    answer: Any = None

    @property
    def _llm_type(self) -> str:
        return "fake"

    def _generate(self, *args, **kwargs):
        raise NotImplementedError

    def with_structured_output(self, schema, *, include_raw=False, **kwargs):
        raw = AIMessage(content="{}", usage_metadata={"input_tokens": 11, "output_tokens": 7, "total_tokens": 18},
                        response_metadata={"finish_reason": "stop"})
        return RunnableLambda(lambda messages: {"raw": raw, "parsed": self.answer, "parsing_error": None})


def test_the_real_ask_model_path(world, monkeypatch):
    perturbed, _, _ = world
    report = JudgeReport(findings=[JudgeFinding(section="summary", excerpt=None, message="x", check="completeness", severity="minor")])
    monkeypatch.setattr(judge_run, "create_chat_model", lambda choice, timeout, tokens: FakeModel(answer=report))
    record = call_judge(CHOICE, perturbed, prepare(perturbed), 1, CallSettings(timeout_seconds=10))
    assert record.ok and record.findings == report.findings
    assert [e.severity for e in record.judge_errors] == ["minor"]


def test_meter_reads_latency_and_tokens():
    meter, run_id = Meter(), uuid.uuid4()
    meter.on_chat_model_start({}, [], run_id=run_id)
    message = AIMessage(content="x", usage_metadata={"input_tokens": 5, "output_tokens": 3, "total_tokens": 8})
    meter.on_llm_end(LLMResult(generations=[[ChatGeneration(message=message)]]), run_id=run_id)
    assert (meter.input_tokens, meter.output_tokens, len(meter.attempt_seconds)) == (5, 3, 1)


def test_parse_model():
    assert parse_model("groq/openai/gpt-oss-120b").model_id == "openai/gpt-oss-120b"
    with pytest.raises(SystemExit):
        parse_model("openai/gpt-5")


def test_cli_golden_only_report(world, tmp_path, monkeypatch):
    """The commands over files, without the dataset of perturbed texts."""

    _, golden, _ = world
    ws = Workspace(tmp_path)
    (tmp_path / "datasets").mkdir()
    (tmp_path / "datasets" / "error_catalog.json").write_text(CATALOG_PATH.read_text(encoding="utf-8"), encoding="utf-8")
    write_json(ws.golden_bases_path, [{
        "base_id": golden.base_id, "size": "medium", "facts": golden.facts, "sections": golden.sections,
        "draft_errors": 0, "changes": [],
    }])
    monkeypatch.setattr(judge_run, "create_chat_model", lambda c, t, k: FakeModel(answer=JudgeReport(findings=[])))
    monkeypatch.setenv("GEMINI_API_KEY", "x")

    with pytest.raises(SystemExit, match="does not exist yet"):
        main(["--root", str(tmp_path), "run", "--model", "gemini/fake-judge"])
    assert main(["--root", str(tmp_path), "run", "--golden-only", "--model", "gemini/fake-judge", "--runs", "2"]) == 0
    assert main(["--root", str(tmp_path), "report", "--golden-only"]) == 0

    report = json.loads((tmp_path / "work" / "judge_eval" / "report.json").read_text(encoding="utf-8"))
    assert report["models"]["gemini/fake-judge"]["golden"]["flagged_raw"] == 0
    assert report["models"]["gemini/fake-judge"]["judge"]["ok"] == 2
    assert Path(tmp_path / "work" / "judge_eval" / "adjudication.json").exists()
