import pytest
from fastapi.testclient import TestClient
from sqlmodel import Session, SQLModel, create_engine
from sqlmodel.pool import StaticPool

import argus.main as main_module
from argus.db import get_session, get_session_factory, init_db


@pytest.fixture
def client(monkeypatch):
    engine = create_engine(
        "sqlite://",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    init_db(engine)
    monkeypatch.setattr(main_module, "init_db", lambda: None)

    def override_get_session():
        with Session(engine) as session:
            yield session

    main_module.app.dependency_overrides[get_session] = override_get_session
    main_module.app.dependency_overrides[get_session_factory] = lambda: (lambda: Session(engine))
    try:
        with TestClient(main_module.app) as test_client:
            yield test_client
    finally:
        main_module.app.dependency_overrides.clear()


@pytest.fixture
def ui_http(monkeypatch):
    """Route the UI's httpx calls to the in-process app instead of a real server."""
    import httpx

    transport = httpx.ASGITransport(app=main_module.app)
    real_async_client = httpx.AsyncClient

    def patched_client(*args, **kwargs):
        kwargs["transport"] = transport
        return real_async_client(*args, **kwargs)

    monkeypatch.setattr(httpx, "AsyncClient", patched_client)
