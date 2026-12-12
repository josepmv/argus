import pytest
from fastapi.testclient import TestClient
from sqlmodel import Session, SQLModel, create_engine
from sqlmodel.pool import StaticPool

import argus.api as api_module
import argus.main as main_module
from argus.config import settings
from argus.db import get_session
from argus.models import AskResponse


@pytest.fixture
def client(monkeypatch):
    engine = create_engine(
        "sqlite://",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    SQLModel.metadata.create_all(engine)
    monkeypatch.setattr(main_module, "init_db", lambda: None)

    def override_get_session():
        with Session(engine) as session:
            yield session

    main_module.app.dependency_overrides[get_session] = override_get_session
    try:
        with TestClient(main_module.app) as test_client:
            yield test_client
    finally:
        main_module.app.dependency_overrides.clear()


def test_health(client: TestClient) -> None:
    resp = client.get("/api/health")
    assert resp.status_code == 200
    assert resp.json() == {"status": "ok", "app": "argus"}


def test_notes_crud(client: TestClient) -> None:
    assert client.get("/api/notes").json() == []

    created = client.post("/api/notes", json={"text": "Hello Argus"})
    assert created.status_code == 201
    data = created.json()
    assert data["id"] == 1
    assert data["text"] == "Hello Argus"

    notes = client.get("/api/notes").json()
    assert len(notes) == 1
    assert notes[0]["text"] == "Hello Argus"


def test_ask_endpoint(client: TestClient, monkeypatch) -> None:
    async def fake_ask_llm(prompt: str, base_url=None, api_key=None, model_name=None) -> AskResponse:
        return AskResponse(
            prompt=prompt,
            model=model_name or settings.openai_model,
            base_url=base_url or settings.openai_base_url,
            answer="Argus Panoptes is the hundred-eyed giant in Greek mythology.",
        )

    monkeypatch.setattr(api_module, "ask_llm", fake_ask_llm)

    resp = client.post("/api/ask", json={})
    assert resp.status_code == 200
    body = resp.json()
    assert body["prompt"] == settings.default_prompt
    assert "hundred-eyed" in body["answer"]


def test_nicegui_index_renders(client: TestClient) -> None:
    resp = client.get("/")
    assert resp.status_code == 200
    assert "Argus" in resp.text
