"""Calls the judge on every case R times and keeps a resumable checkpoint (JSONL, key = model, case_id, run).

The call is `ask_model(..., schema=JudgeReport)` as graph._judge makes it, with a generous timeout and no fallback
model. Retries (invalid output, rate limits) are ask_model's business. A failed call is stored but does not count
as done, so running again only repeats the failed ones.
"""

import os
import threading
import time
from concurrent.futures import ThreadPoolExecutor
from datetime import UTC, datetime
from pathlib import Path

from fastapi import HTTPException
from pydantic import BaseModel, SecretStr

from evaluations.judge_eval.run_eval.cases import EvalCase, Prepared, prepare
from src.api.models.explanation_models import ExplanationError, ModelChoice
from src.explanation import chat_models, config, llm_providers
from src.explanation.chat_models import (
    ModelCallError,
    OutOfTimeError,
    create_chat_model,
)
from src.explanation.checks import errors_from_judge
from src.explanation.llm_providers import ALLOWED_PROVIDERS
from src.explanation.schemas import JudgeFinding, JudgeReport

ENV_API_KEYS = {"gemini": ("GEMINI_API_KEY", "GOOGLE_API_KEY"), "groq": ("GROQ_API_KEY",)}
DEFAULT_TIMEOUT_SECONDS = 120.0


def parse_model(spec: str) -> ModelChoice:
    """'gemini/gemini-flash-lite-latest' or 'groq/openai/gpt-oss-120b' (the model id may have slashes)."""

    provider, _, model_id = spec.partition("/")
    if provider not in ALLOWED_PROVIDERS or not model_id:
        raise SystemExit(f"Bad model {spec!r}: use <provider>/<model_id> with provider in {list(ALLOWED_PROVIDERS)}.")
    return ModelChoice(provider=provider, model_id=model_id)  # type: ignore[arg-type]


def model_name(choice: ModelChoice) -> str:
    return f"{choice.provider}/{choice.model_id}"


def use_env_api_keys() -> None:
    """API key from the environment (GEMINI_API_KEY, GROQ_API_KEY), else from the OS keyring where the app keeps it."""

    keyring_lookup = llm_providers.get_api_key

    def get_api_key(provider: str) -> SecretStr:
        for name in ENV_API_KEYS.get(provider, ()):
            if value := os.environ.get(name, "").strip():
                return SecretStr(value)
        return keyring_lookup(provider)  # type: ignore[arg-type]

    llm_providers.get_api_key = get_api_key  # type: ignore[assignment]


def check_api_keys(choices: list[ModelChoice]) -> None:
    for choice in choices:
        try:
            llm_providers.get_api_key(choice.provider)
        except HTTPException as error:
            raise SystemExit(
                f"No API key for {choice.provider} ({error.detail}). Set {' or '.join(ENV_API_KEYS[choice.provider])} "
                "or save the key in the app."
            ) from error


# ------------------------------------------------------------------ checkpoint


class JudgeRecord(BaseModel):
    model: str
    case_id: str
    run: int
    status: str  # "ok", or what went wrong (a ModelErrorKind or "out_of_time").
    findings: list[JudgeFinding] = []  # The raw answer of the judge.
    judge_errors: list[ExplanationError] = []  # errors_from_judge of that answer.
    seconds: float = 0  # The whole call.
    error: str | None = None
    finished_at: str = ""

    @property
    def key(self) -> tuple[str, str, int]:
        return (self.model, self.case_id, self.run)

    @property
    def ok(self) -> bool:
        return self.status == "ok"


def read_history(path: Path) -> list[JudgeRecord]:
    """Every call ever made, in order (failed ones included, even if a later call of the same key succeeded).
    Unreadable lines are skipped. Lines of older versions load fine (extra keys ignored)."""

    history: list[JudgeRecord] = []
    if path.exists():
        for line in path.read_text(encoding="utf-8").splitlines():
            try:
                history.append(JudgeRecord.model_validate_json(line))
            except ValueError:
                continue
    return history


def read_records(path: Path) -> dict[tuple[str, str, int], JudgeRecord]:
    """The current state: the last call of each (model, case, run)."""

    return {record.key: record for record in read_history(path)}


class Checkpoint:
    def __init__(self, path: Path) -> None:
        self.path = path
        self._lock = threading.Lock()
        self.records = read_records(path)

    def done(self, key: tuple[str, str, int]) -> bool:
        return key in self.records and self.records[key].ok

    def add(self, record: JudgeRecord) -> None:
        with self._lock:
            self.path.parent.mkdir(parents=True, exist_ok=True)
            with self.path.open("a", encoding="utf-8") as file:
                file.write(record.model_dump_json() + "\n")
            self.records[record.key] = record


# ------------------------------------------------------------------ calls


def call_judge(choice: ModelChoice, case: EvalCase, prepared: Prepared, run: int, timeout: float) -> JudgeRecord:
    started = time.monotonic()
    report, status, error = None, "ok", None
    try:
        report = chat_models.ask_model(
            choice,
            prepared.messages,
            schema=JudgeReport,
            run_name="judge eval",
            create_model=create_chat_model,
            timeout_seconds=timeout,
            deadline=started + 2 * timeout + 30,
            max_output_tokens=config.JUDGE_OUTPUT_TOKENS,
        )
    except ModelCallError as failure:
        status, error = failure.kind, "; ".join(str(item) for item in failure.failures)[:500] or str(failure)
    except OutOfTimeError:
        status, error = "out_of_time", "ask_model ran out of its own deadline"

    return JudgeRecord(
        model=model_name(choice),
        case_id=case.case_id,
        run=run,
        status=status,
        findings=report.findings if report else [],
        judge_errors=errors_from_judge(report, prepared.sections) if report else [],
        seconds=round(time.monotonic() - started, 3),
        error=error,
        finished_at=datetime.now(UTC).isoformat(timespec="seconds"),
    )


def run_judges(
    cases: list[EvalCase],
    models: list[ModelChoice],
    runs: int,
    checkpoint: Checkpoint,
    timeout: float = DEFAULT_TIMEOUT_SECONDS,
    workers: int = 1,
    cooldown: float = 0,
) -> None:
    """Makes every missing (model, case, run)."""

    prepared = {case.case_id: prepare(case) for case in cases}
    jobs = [
        (choice, case, run)
        for choice in models
        for case in cases
        for run in range(1, runs + 1)
        if not checkpoint.done((model_name(choice), case.case_id, run))
    ]
    print(f"[judge] {len(cases) * len(models) * runs - len(jobs)} calls already done, {len(jobs)} to make.")

    def work(job: tuple[ModelChoice, EvalCase, int]) -> JudgeRecord:
        choice, case, run = job
        record = call_judge(choice, case, prepared[case.case_id], run, timeout)
        checkpoint.add(record)
        print(f"[judge] {record.model} {record.case_id} run {run}: {record.status} ({record.seconds:.1f} s)")
        if cooldown:
            time.sleep(cooldown)
        return record

    with ThreadPoolExecutor(max_workers=max(1, workers)) as pool:
        made = list(pool.map(work, jobs))
    if failed := sum(not r.ok for r in made):
        print(f"[judge] {failed} calls failed. Run the command again to repeat only those.")
