"""Files of the builder: where each stage reads and writes, and how ChatGPT replies are read."""

import json
import re
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from pydantic import BaseModel, ValidationError

from evaluations.judge_eval.build_dataset.models import (
    Catalog,
    GenerationConfigs,
)

FENCE_PATTERN = re.compile(r"```(?:json)?\s*(.*?)```", re.DOTALL)


class ReplyFormatError(ValueError):
    """The reply of ChatGPT cannot be read. The message goes into the fix prompt."""


@dataclass(frozen=True)
class Workspace:
    """root is the evals/ directory."""

    root: Path

    @property
    def datasets(self) -> Path:
        return self.root / "datasets"

    @property
    def work(self) -> Path:
        return self.root / "work" / "judge_dataset"

    # Inputs written by hand.
    @property
    def configs_path(self) -> Path:
        return self.datasets / "generation_configs.json"

    @property
    def catalog_path(self) -> Path:
        return self.datasets / "error_catalog.json"

    # Final outputs.
    @property
    def golden_bases_path(self) -> Path:
        return self.datasets / "golden_bases.json"

    @property
    def dataset_path(self) -> Path:
        return self.datasets / "detector_dataset.json"

    @property
    def plan_path(self) -> Path:
        return self.work / "plan.json"

    @property
    def waivers_path(self) -> Path:
        """Problems of the perturbed replies that the user accepted: {guide_id: {issue_id: message}}."""

        return self.work / "waivers.json"

    def file(self, stage: str, name: str, suffix: str) -> Path:
        """work/<stage>/<name><suffix>. The parent directory is created when it is written."""

        return self.work / stage / f"{name}{suffix}"


def write_text(path: Path, text: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = path.with_suffix(path.suffix + ".tmp")
    temporary.write_text(text, encoding="utf-8")
    temporary.replace(path)


def ensure_blank(path: Path) -> None:
    """Creates an empty file to paste a reply into. An existing file is never touched."""

    if not path.exists():
        write_text(path, "")


def has_reply(path: Path) -> bool:
    return path.exists() and bool(path.read_text(encoding="utf-8").strip())


def write_json(path: Path, value: BaseModel | list[BaseModel] | Any) -> None:
    if isinstance(value, BaseModel):
        value = value.model_dump(mode="json")
    elif isinstance(value, list):
        value = [item.model_dump(mode="json") if isinstance(item, BaseModel) else item for item in value]
    write_text(path, json.dumps(value, ensure_ascii=False, indent=2) + "\n")


def read_json(path: Path) -> Any:
    return json.loads(path.read_text(encoding="utf-8"))


def load_model[ModelType: BaseModel](path: Path, model: type[ModelType]) -> ModelType:
    return model.model_validate_json(path.read_text(encoding="utf-8"))


def load_catalog(workspace: Workspace) -> Catalog:
    return load_model(workspace.catalog_path, Catalog)


def load_configs(workspace: Workspace) -> GenerationConfigs:
    return load_model(workspace.configs_path, GenerationConfigs)


# ------------------------------------------------------------------ ChatGPT replies


def extract_json_object(text: str) -> dict[str, Any]:
    """The first JSON object in the text: inside a ```json fence if there is one, or anywhere."""

    candidates = FENCE_PATTERN.findall(text) or [text]
    decoder = json.JSONDecoder()

    for candidate in candidates:
        for start in (match.start() for match in re.finditer(r"\{", candidate)):
            try:
                value, _ = decoder.raw_decode(candidate[start:])
            except json.JSONDecodeError:
                continue
            if isinstance(value, dict):
                return value

    raise ReplyFormatError("No valid JSON object was found in the reply.")


def parse_reply[ModelType: BaseModel](text: str, model: type[ModelType]) -> ModelType:
    data = extract_json_object(text)
    try:
        return model.model_validate(data)
    except ValidationError as error:
        problems = "; ".join(
            f"{'.'.join(str(part) for part in item['loc']) or 'reply'}: {item['msg']}"
            for item in error.errors()
        )
        raise ReplyFormatError(f"The JSON does not follow the requested format ({problems}).") from error
