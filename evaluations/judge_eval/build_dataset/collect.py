"""Steps 1-2: call the explanation endpoint for every config and extract the sections and facts."""

import time
from collections.abc import Iterable, Iterator
from dataclasses import dataclass

import httpx

from evaluations.judge_eval.build_dataset.models import (
    SECTIONS,
    BaseConfig,
    GenerationConfigs,
    GoldenDraft,
)
from evaluations.judge_eval.build_dataset.textutil import display_to_raw
from evaluations.judge_eval.build_dataset.workspace import (
    Workspace,
    load_model,
    write_json,
)
from src.api.models.explanation_models import ExplanationResponse, ExplanationSettings


class GenerationError(RuntimeError):
    pass


@dataclass(frozen=True)
class SseEvent:
    name: str
    data: str


def iter_sse(lines: Iterable[str]) -> Iterator[SseEvent]:
    """Server-sent events from the lines of a stream."""

    name, data = "message", []
    for line in lines:
        if line == "":
            if data:
                yield SseEvent(name, "\n".join(data))
            name, data = "message", []
        elif line.startswith("event:"):
            name = line.removeprefix("event:").strip()
        elif line.startswith("data:"):
            data.append(line.removeprefix("data:").removeprefix(" "))
    if data:
        yield SseEvent(name, "\n".join(data))


def request_explanation(
    client: httpx.Client, api_url: str, base: BaseConfig, settings: ExplanationSettings
) -> ExplanationResponse:
    """Saves the settings, asks for a NEW explanation (refresh=true) and waits for its result."""

    client.put(f"{api_url}/explanation/settings", json=settings.model_dump(mode="json")).raise_for_status()

    with client.stream(
        "POST",
        f"{api_url}/explanation/{base.dataset_id}",
        params={"refresh": "true"},
        json=base.request,
    ) as response:
        if response.is_error:
            response.read()
            raise GenerationError(f"{base.base_id}: HTTP {response.status_code}: {response.text[:800]}")
        for event in iter_sse(response.iter_lines()):
            if event.name == "result":
                return ExplanationResponse.model_validate_json(event.data)
            if event.name in ("failure", "cancelled"):
                raise GenerationError(f"{base.base_id}: the endpoint answered '{event.name}': {event.data[:500]}")

    raise GenerationError(f"{base.base_id}: the stream ended without a result.")


def build_draft(base: BaseConfig, response: ExplanationResponse, settings: ExplanationSettings) -> GoldenDraft:
    """The sections with the tags of the checks (<pw>ID</pw>) instead of the interface ones."""

    texts = {section.id: display_to_raw(section.text.strip()) for section in response.sections}
    missing = [name for name in SECTIONS if name not in texts]
    if missing:
        raise GenerationError(f"{base.base_id}: sections missing in the response: {missing}")

    errors = [
        error.model_copy(update={"excerpt": display_to_raw(error.excerpt) if error.excerpt else None})
        for error in response.verification.errors
    ]
    return GoldenDraft(
        base_id=base.base_id,
        size=base.size,
        facts=response.facts,
        sections={name: texts[name] for name in SECTIONS},
        detected_errors=errors,
        generator=f"{settings.generator.provider}/{settings.generator.model_id}" if settings.generator else "?",
        judge=f"{settings.judge.provider}/{settings.judge.model_id}" if settings.judge else None,
        corrections_used=response.verification.corrections_used,
        verified=response.verification.verified,
        ran_out_of_time=response.time_limit is not None,
    )


@dataclass(frozen=True)
class CollectResult:
    drafts: list[GoldenDraft]
    failed: dict[str, str]  # base_id -> reason. Rerun `collect` to retry only these.


def collect_all(
    workspace: Workspace,
    configs: GenerationConfigs,
    force: bool = False,
    only: frozenset[str] = frozenset(),
) -> CollectResult:
    """One request per base, saved as soon as it finishes so that an interruption loses nothing.

    Bases that already have a draft are skipped (unless force). A failed base is reported at the end
    and the rest go on. A text where some section was filled in by code (time ran out) is not kept.
    only: generate just these base ids (after expanding `count`).
    """

    drafts: list[GoldenDraft] = []
    failed: dict[str, str] = {}
    timeout = httpx.Timeout(configs.timeout_seconds)
    requested = False

    with httpx.Client(timeout=timeout) as client:
        for base in configs.expanded():
            path = workspace.file("drafts", base.base_id, ".json")
            if only and base.base_id not in only:
                continue
            if path.exists() and not force:
                drafts.append(load_model(path, GoldenDraft))
                print(f"[collect] {base.base_id}: draft already there")
                continue

            if requested:  # Not before the first request, and not for skipped bases.
                print(f"[collect] cooling down {configs.cooldown_seconds:g} s")
                time.sleep(configs.cooldown_seconds)
            requested = configs.cooldown_seconds > 0

            settings = base.settings or configs.default_settings
            try:
                response = request_explanation(client, configs.api_url, base, settings)
                draft = build_draft(base, response, settings)
            except (GenerationError, httpx.HTTPError) as error:
                failed[base.base_id] = str(error) or type(error).__name__
                print(f"[collect] {base.base_id}: FAILED: {failed[base.base_id][:300]}")
                continue

            write_json(workspace.file("raw", base.base_id, ".json"), response)
            if draft.ran_out_of_time:
                failed[base.base_id] = "ran out of time (raise TIME_BUDGET_SECONDS on the backend)"
                print(f"[collect] {base.base_id}: FAILED: {failed[base.base_id]}")
                continue

            write_json(path, draft)
            drafts.append(draft)
            print(
                f"[collect] {base.base_id}: {len(draft.detected_errors)} errors left, "
                f"{draft.corrections_used} corrections"
            )

    return CollectResult(drafts, failed)