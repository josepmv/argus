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


@pytest.mark.parametrize("resource", ["projects", "tags"])
def test_master_table_crud(client: TestClient, resource: str) -> None:
    base = f"/api/{resource}"

    assert client.get(base).json() == []

    # Create (ignores caller-supplied id, trims whitespace)
    r1 = client.post(base, json={"id": 999, "name": "  Zebra  "})
    assert r1.status_code == 201
    item1 = r1.json()
    assert item1["id"] != 999
    assert item1["name"] == "Zebra"

    r2 = client.post(base, json={"name": "alpha"})
    assert r2.status_code == 201
    item2 = r2.json()

    # List returns alphabetical case-insensitive order
    listed = client.get(base).json()
    assert [i["name"] for i in listed] == ["alpha", "Zebra"]

    # Get single
    got = client.get(f"{base}/{item1['id']}")
    assert got.status_code == 200
    assert got.json() == item1

    # Rename to different casing of own name succeeds (no self-conflict)
    renamed_same = client.patch(f"{base}/{item2['id']}", json={"name": "Alpha"})
    assert renamed_same.status_code == 200
    assert renamed_same.json() == {"id": item2["id"], "name": "Alpha"}

    # Rename ignores caller-supplied id
    renamed = client.patch(f"{base}/{item1['id']}", json={"id": 888, "name": "  Beta  "})
    assert renamed.status_code == 200
    assert renamed.json() == {"id": item1["id"], "name": "Beta"}

    # Delete returns 204 and removes record
    deleted = client.delete(f"{base}/{item1['id']}")
    assert deleted.status_code == 204
    assert deleted.content == b""
    assert client.get(f"{base}/{item1['id']}").status_code == 404


@pytest.mark.parametrize("resource", ["projects", "tags"])
def test_master_table_validation_and_conflicts(client: TestClient, resource: str) -> None:
    base = f"/api/{resource}"

    # Empty / whitespace name on create -> 400
    assert client.post(base, json={"name": "   "}).status_code == 400

    created = client.post(base, json={"name": "Restaurant"}).json()
    other = client.post(base, json={"name": "Travel"}).json()

    # Case-insensitive & whitespace-padded duplicate on create -> 409
    assert client.post(base, json={"name": "  restaurant  "}).status_code == 409

    # Empty / whitespace name on update -> 400
    assert client.patch(f"{base}/{created['id']}", json={"name": "  "}).status_code == 400

    # Case-insensitive duplicate on update -> 409
    assert client.patch(f"{base}/{other['id']}", json={"name": "RESTAURANT"}).status_code == 409

    # Missing IDs -> 404
    assert client.get(f"{base}/9999").status_code == 404
    assert client.patch(f"{base}/9999", json={"name": "Nope"}).status_code == 404
    assert client.delete(f"{base}/9999").status_code == 404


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


def test_root_redirects_to_projects(client: TestClient) -> None:
    resp = client.get("/", follow_redirects=False)
    assert resp.status_code == 307
    assert resp.headers["location"] == "/projects"


@pytest.mark.parametrize("path,resource,sample_name", [
    ("/projects", "projects", "Holiday Trip July 2026"),
    ("/tags", "tags", "restaurant"),
])
def test_master_table_pages_render(
    client: TestClient,
    monkeypatch,
    path: str,
    resource: str,
    sample_name: str,
) -> None:
    import httpx

    transport = httpx.ASGITransport(app=main_module.app)
    real_async_client = httpx.AsyncClient

    def patched_client(*args, **kwargs):
        kwargs["transport"] = transport
        return real_async_client(*args, **kwargs)

    monkeypatch.setattr(httpx, "AsyncClient", patched_client)

    # Empty state renders without API connection errors
    empty_resp = client.get(path)
    assert empty_resp.status_code == 200
    assert "Argus" in empty_resp.text
    assert "Failed to load" not in empty_resp.text
    assert f"No {resource} yet" in empty_resp.text

    # Populated state renders the name and does not expose synthetic id
    created = client.post(f"/api/{resource}", json={"name": sample_name}).json()
    resp = client.get(path)
    assert resp.status_code == 200
    assert "Failed to load" not in resp.text
    assert f'"text":"{sample_name}"' in resp.text or f'"text": "{sample_name}"' in resp.text
    assert f"#{created['id']}:" not in resp.text


def test_db_enforces_case_insensitive_uniqueness(client: TestClient) -> None:
    from sqlalchemy.exc import IntegrityError
    from argus.models import Project

    gen = main_module.app.dependency_overrides[get_session]()
    session = next(gen)
    try:
        session.add(Project(name="Travel"))
        session.commit()
        session.add(Project(name="travel"))
        with pytest.raises(IntegrityError):
            session.commit()
        session.rollback()
    finally:
        session.close()


def test_integrity_error_on_commit_returns_409(client: TestClient, monkeypatch) -> None:
    from sqlalchemy.exc import IntegrityError

    orig_override = main_module.app.dependency_overrides[get_session]

    def failing_session():
        gen = orig_override()
        session = next(gen)
        orig_commit = session.commit

        def raise_integrity():
            raise IntegrityError("INSERT", {}, Exception("UNIQUE constraint failed"))

        monkeypatch.setattr(session, "commit", raise_integrity)
        try:
            yield session
        finally:
            monkeypatch.setattr(session, "commit", orig_commit)
            session.close()

    main_module.app.dependency_overrides[get_session] = failing_session
    resp = client.post("/api/projects", json={"name": "RaceCondition"})
    assert resp.status_code == 409


def test_ui_api_helper_handles_204(monkeypatch) -> None:
    import asyncio
    import httpx
    from argus.ui.client import api_request

    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(status_code=204)

    transport = httpx.MockTransport(handler)
    real_async_client = httpx.AsyncClient

    def patched_client(*args, **kwargs):
        kwargs["transport"] = transport
        return real_async_client(*args, **kwargs)

    monkeypatch.setattr(httpx, "AsyncClient", patched_client)
    result = asyncio.run(api_request("DELETE", "/api/projects/1"))
    assert result is None


@pytest.mark.parametrize("body", [b"not-json", b'["list-not-dict"]'])
def test_ui_api_helper_handles_malformed_error_json(monkeypatch, body: bytes) -> None:
    import asyncio
    import httpx
    from argus.ui.client import api_request

    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(
            status_code=500,
            headers={"Content-Type": "application/json"},
            content=body,
        )

    transport = httpx.MockTransport(handler)
    real_async_client = httpx.AsyncClient

    def patched_client(*args, **kwargs):
        kwargs["transport"] = transport
        return real_async_client(*args, **kwargs)

    monkeypatch.setattr(httpx, "AsyncClient", patched_client)
    with pytest.raises(RuntimeError, match="HTTP 500"):
        asyncio.run(api_request("GET", "/api/projects"))
