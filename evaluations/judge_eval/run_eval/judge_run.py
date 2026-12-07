"""Calls the judge on every case R times, with the production code path, and keeps a resumable checkpoint.

The call is `ask_model(..., schema=JudgeReport)` exactly as graph._judge makes it (same prompt, same
model factory, so the same temperature), with two differences that the spec asks for: a generous
timeout (a slow answer is not a miss) and no fallback model (one judge is measured at a time).
The checkpoint is a JSONL file; its key is (model, case_id, run). Only successful calls count as done,
so running the command again retries the failed ones.
"""

import os
import threading
import time
from collections.abc import Callable
from concurrent.futures import ThreadPoolExecutor, as_completed
from dataclasses import dataclass, field
from datetime import UTC, datetime
from pathlib import Path
from typing import Any
from uuid import UUID

from fastapi import HTTPException
from langchain_core.callbacks import BaseCallbackHandler
from pydantic import BaseModel, SecretStr

from evaluations.judge_eval.run_eval.cases import EvalCase, Prepared, prepare
from src.api.models.explanation_models import ExplanationError, ModelChoice
from src.explanation import chat_models, config, llm_providers
from src.explanation.chat_models import (
    ModelCallError,
    ModelFactory,
    OutOfTimeError,
    create_chat_model,
)
from src.explanation.checks import errors_from_judge
from src.explanation.llm_providers import ALLOWED_PROVIDERS
from src.explanation.schemas import JudgeFinding, JudgeReport

ENV_API_KEYS = {"gemini": ("GEMINI_API_KEY", "GOOGLE_API_KEY"), "groq": ("GROQ_API_KEY",)}
RETRIED_KINDS = ("rate_limit", "unavailable")  # Provider problems that say nothing about the judge.
DEFAULT_TIMEOUT_SECONDS = 120.0


# ------------------------------------------------------------------ models and keys


def parse_model(spec: str) -> ModelChoice:
    """'gemini/gemini-flash-lite-latest' or 'groq/openai/gpt-oss-120b' (the model id may have slashes)."""

    provider, _, model_id = spec.partition("/")
    if provider not in ALLOWED_PROVIDERS or not model_id:
        raise SystemExit(f"Bad model {spec!r}: use <provider>/<model_id> with provider in {list(ALLOWED_PROVIDERS)}.")
    return ModelChoice(provider=provider, model_id=model_id)  # type: ignore[arg-type]


def model_name(choice: ModelChoice) -> str:
    return f"{choice.provider}/{choice.model_id}"


def use_env_api_keys() -> None:
    """The API key comes from the environment (GEMINI_API_KEY, GROQ_API_KEY) and, if it is not there,
    from the OS keyring where the app keeps it. Patches only what create_chat_model uses to find the key."""

    keyring_lookup = llm_providers.get_api_key

    def get_api_key(provider: str) -> SecretStr:
        for name in ENV_API_KEYS.get(provider, ()):
            if value := os.environ.get(name, "").strip():
                return SecretStr(value)
        return keyring_lookup(provider)  # type: ignore[arg-type]

    llm_providers.get_api_key = get_api_key  # type: ignore[assignment]


def check_api_keys(choices: list[ModelChoice]) -> None:
    """Fails before the first call, not after thirty failed ones."""

    for choice in choices:
        try:
            llm_providers.get_api_key(choice.provider)
        except HTTPException as error:
            raise SystemExit(
                f"No API key for {choice.provider} ({error.detail}). Set {' or '.join(ENV_API_KEYS[choice.provider])} "
                "or save the key in the app."
            ) from error


# ------------------------------------------------------------------ measuring one call


class Meter(BaseCallbackHandler):
    """Latency of each real request (retries are separate requests) and the tokens of all of them."""

    def __init__(self) -> None:
        self.attempt_seconds: list[float] = []
        self.input_tokens = 0
        self.output_tokens = 0
        self._started: dict[UUID, float] = {}

    def on_chat_model_start(self, serialized: Any, messages: Any, *, run_id: UUID, **kwargs: Any) -> None:
        self._started[run_id] = time.monotonic()

    def on_llm_start(self, serialized: Any, prompts: Any, *, run_id: UUID, **kwargs: Any) -> None:
        self._started[run_id] = time.monotonic()

    def _finish(self, run_id: UUID) -> None:
        if (started := self._started.pop(run_id, None)) is not None:
            self.attempt_seconds.append(time.monotonic() - started)

    def on_llm_end(self, response: Any, *, run_id: UUID, **kwargs: Any) -> None:
        self._finish(run_id)
        for generations in response.generations:
            for generation in generations:
                usage = getattr(getattr(generation, "message", None), "usage_metadata", None) or {}
                self.input_tokens += usage.get("input_tokens", 0)
                self.output_tokens += usage.get("output_tokens", 0)

    def on_llm_error(self, error: BaseException, *, run_id: UUID, **kwargs: Any) -> None:
        self._finish(run_id)


def metered_factory(meter: Meter) -> ModelFactory:
    def create(choice: ModelChoice, timeout_seconds: float, max_output_tokens: int):
        model = create_chat_model(choice, timeout_seconds, max_output_tokens)
        model.callbacks = [meter]
        return model

    return create


# ------------------------------------------------------------------ the checkpoint


class JudgeRecord(BaseModel):
    model: str
    case_id: str
    run: int
    status: str  # "ok", or what went wrong: a ModelErrorKind or "out_of_time".
    findings: list[JudgeFinding] = []  # The raw answer of the judge.
    judge_errors: list[ExplanationError] = []  # errors_from_judge of that answer, as the pipeline reports them.
    seconds: float = 0  # The whole call, retries inside ask_model included.
    last_attempt_seconds: float | None = None  # The last request: what JUDGE_TIMEOUT_SECONDS applies to.
    attempts: int = 0  # Real requests made (more than one: an invalid answer or a rate limit was retried).
    input_tokens: int = 0
    output_tokens: int = 0
    error: str | None = None
    finished_at: str = ""

    @property
    def key(self) -> tuple[str, str, int]:
        return (self.model, self.case_id, self.run)

    @property
    def ok(self) -> bool:
        return self.status == "ok"


class Checkpoint:
    """Append-only JSONL. The last line of a key wins."""

    def __init__(self, path: Path) -> None:
        self.path = path
        self._lock = threading.Lock()
        self.records: dict[tuple[str, str, int], JudgeRecord] = {}
        if path.exists():
            for line in path.read_text(encoding="utf-8").splitlines():
                if line.strip():
                    record = JudgeRecord.model_validate_json(line)
                    self.records[record.key] = record

    def done(self, key: tuple[str, str, int]) -> bool:
        return key in self.records and self.records[key].ok

    def add(self, record: JudgeRecord) -> None:
        with self._lock:
            self.path.parent.mkdir(parents=True, exist_ok=True)
            with self.path.open("a", encoding="utf-8") as file:
                file.write(record.model_dump_json() + "\n")
            self.records[record.key] = record


# ------------------------------------------------------------------ one call

Ask = Callable[..., JudgeReport]  # ask_model, or a stub in the tests.


@dataclass(frozen=True)
class CallSettings:
    timeout_seconds: float = DEFAULT_TIMEOUT_SECONDS
    retries: int = 3  # Extra calls after a rate limit or an unavailable provider.
    retry_wait_seconds: float = 30
    cooldown_seconds: float = 0  # After every call, to stay under a rate limit.
    ask: Ask = field(default=chat_models.ask_model)


def call_judge(choice: ModelChoice, case: EvalCase, prepared: Prepared, run: int, settings: CallSettings) -> JudgeRecord:
    meter = Meter()
    name = model_name(choice)
    status, report, error, seconds = "ok", None, None, 0.0

    for attempt in range(settings.retries + 1):
        started = time.monotonic()
        try:
            report = settings.ask(
                choice,
                prepared.messages,
                schema=JudgeReport,
                run_name="judge eval",
                create_model=metered_factory(meter),
                timeout_seconds=settings.timeout_seconds,
                # Room for a retry of an invalid answer, which ask_model does by itself.
                deadline=started + 2 * settings.timeout_seconds + 30,
                max_output_tokens=config.JUDGE_OUTPUT_TOKENS,
            )
            status, error = "ok", None
        except ModelCallError as failure:
            status, error = failure.kind, "; ".join(str(item) for item in failure.failures)[:500] or str(failure)
        except OutOfTimeError:
            status, error = "out_of_time", "ask_model ran out of its own deadline"
        seconds = time.monotonic() - started

        if status == "ok" or status not in RETRIED_KINDS or attempt == settings.retries:
            break
        time.sleep(settings.retry_wait_seconds)

    return JudgeRecord(
        model=name,
        case_id=case.case_id,
        run=run,
        status=status,
        findings=report.findings if report else [],
        judge_errors=errors_from_judge(report, prepared.sections) if report else [],
        seconds=round(seconds, 3),
        last_attempt_seconds=round(meter.attempt_seconds[-1], 3) if meter.attempt_seconds else None,
        attempts=len(meter.attempt_seconds),
        input_tokens=meter.input_tokens,
        output_tokens=meter.output_tokens,
        error=error,
        finished_at=datetime.now(UTC).isoformat(timespec="seconds"),
    )


# ------------------------------------------------------------------ all of them


def run_judges(
    cases: list[EvalCase],
    models: list[ModelChoice],
    runs: int,
    checkpoint: Checkpoint,
    settings: CallSettings,
    workers: int = 1,
) -> list[JudgeRecord]:
    """Every missing (model, case, run), grouped by (model, case) so repeated runs reuse prompt caches.
    Returns the records of this execution."""

    prepared = {case.case_id: prepare(case) for case in cases}
    jobs = [
        (choice, case, run)
        for choice in models
        for case in cases
        for run in range(1, runs + 1)
        if not checkpoint.done((model_name(choice), case.case_id, run))
    ]
    total = len(cases) * len(models) * runs
    print(f"[judge] {total - len(jobs)}/{total} calls already done, {len(jobs)} to make.")

    def work(job: tuple[ModelChoice, EvalCase, int]) -> JudgeRecord:
        choice, case, run = job
        record = call_judge(choice, case, prepared[case.case_id], run, settings)
        checkpoint.add(record)
        if settings.cooldown_seconds and record.status != "too_large":
            time.sleep(settings.cooldown_seconds)
        return record

    made: list[JudgeRecord] = []
    with ThreadPoolExecutor(max_workers=max(1, workers)) as pool:
        futures = [pool.submit(work, job) for job in jobs]
        for index, future in enumerate(as_completed(futures), 1):
            record = future.result()
            made.append(record)
            detail = (
                f"{len(record.findings)} findings, {record.last_attempt_seconds or record.seconds:.1f} s"
                if record.ok else f"FAILED {record.status}: {record.error}"
            )
            print(f"[judge] {index}/{len(jobs)} {record.model} {record.case_id} run {record.run}: {detail}")

    failed = [record for record in made if not record.ok]
    if failed:
        print(f"[judge] {len(failed)} calls failed. Run the command again to retry only those.")
    return made


def load_records(path: Path) -> list[JudgeRecord]:
    return list(Checkpoint(path).records.values())
