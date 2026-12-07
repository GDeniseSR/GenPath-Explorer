from unittest import mock

from fastapi.testclient import TestClient
from langchain_core.messages import AIMessage

from src.api import explanation as api
from src.api.models.explanation_models import ExplanationSettings, ModelChoice
from src.app import create_app
from src.app_context import AppContext
from src.database import Database
from tests.explanation.graph_test import FakeModel, sample_facts

BODY = {"collection": "Hallmark", "cell_types": ["Fibroblasts", "Macrophages"]}
GOOD = AIMessage(content="- HALLMARK_P53_PATHWAY en Fibroblasts y Macrophages.\n- TP53 y HALLMARK_HYPOXIA.")


def make_client(tmp_path, facts_holder):
    database = Database(tmp_path / "t.sqlite3")
    dataset_id = database.create_dataset("d")
    app = create_app(AppContext(database, gene_annotations=None))
    database.update_preferences({api.SETTINGS_KEY: ExplanationSettings(
        generator=ModelChoice(provider="gemini", model_id="g"), use_judge=False).model_dump()})
    return TestClient(app, base_url="http://127.0.0.1:28473"), dataset_id, database


def events(response):
    out, name = [], None
    for line in response.text.splitlines():
        if line.startswith("event:"):
            name = line.split(":", 1)[1].strip()
        elif line.startswith("data:") and name:
            out.append(name)
    return out


def test_cache_flow(tmp_path):
    facts = {"v": sample_facts()}
    client, dataset_id, database = make_client(tmp_path, facts)
    calls = []

    def create_model(*_):
        calls.append(1)
        return FakeModel(reply=GOOD)

    patches = [
        mock.patch.object(api, "load_for_request", lambda *a, **k: (5, [])),
        mock.patch.object(api, "build_facts", lambda *a, **k: facts["v"]),
        mock.patch.object(api, "get_api_key", lambda p: "key"),
        mock.patch.object(api, "create_chat_model", create_model),
    ]
    for p in patches:
        p.start()
    try:
        url = f"/api/explanation/{dataset_id}"
        assert client.post(url + "/cached", json=BODY).json() == {"explanation": None}

        first = client.post(url, json=BODY)
        assert "result" in events(first) and calls
        n = len(calls)

        cached = client.post(url + "/cached", json=BODY).json()["explanation"]
        assert cached["cached_at"] and cached["data_version"] == 5
        assert [s["id"] for s in cached["sections"]] == [
            "summary", "similarities", "differences", "common_genes", "limitations"
        ]
        assert all(f"## {s['title']}\n{s['text']}" in cached["text"] for s in cached["sections"])

        second = client.post(url, json=BODY)  # Served from the cache: no model call.
        assert events(second) == ["result"] and len(calls) == n

        client.post(url + "?refresh=true", json=BODY)  # Refresh calls the model again.
        assert len(calls) > n

        facts["v"] = {**sample_facts(), "collection": "Other"}  # Other facts, nothing saved.
        assert client.post(url + "/cached", json=BODY).json() == {"explanation": None}

        settings = ExplanationSettings(
            generator=ModelChoice(provider="gemini", model_id="other"), use_judge=False)
        database.update_preferences({api.SETTINGS_KEY: settings.model_dump()})  # Another model.
        assert client.post(url + "/cached", json=BODY).json() == {"explanation": None}

        assert database.delete_dataset(dataset_id)  # Saved explanations go with the dataset.
    finally:
        for p in patches:
            p.stop()
