import asyncio
import threading
import time
from datetime import datetime
from decimal import Decimal

import argus.main as main_module
from argus.api import get_business_job_manager
from argus.classification.business_service import BusinessIdentificationJobManager
from argus.classification.schemas import BusinessIdentificationResult, IdentifiedBusiness
from argus.db import get_session_factory
from argus.models import UNKNOWN_BUSINESS_ID, Transaction


def _seed_transactions(descriptions: list[str]) -> None:
    factory = main_module.app.dependency_overrides[get_session_factory]()
    with factory() as session:
        for idx, desc in enumerate(descriptions, start=1):
            session.add(
                Transaction(
                    account_id=1,
                    purchased_at=datetime(2026, 2, idx, 10, 0),
                    description=desc,
                    amount=Decimal("-12.50"),
                )
            )
        session.commit()


def test_list_businesses_includes_unknown_sentinel(client):
    resp = client.get("/api/businesses")
    assert resp.status_code == 200
    data = resp.json()
    assert any(b["id"] == UNKNOWN_BUSINESS_ID and b["business_name"] == "Unidentified" for b in data)


def test_admin_start_runs_job_and_updates_status_and_businesses(client):
    _seed_transactions(["Decathlon", "Decathlon", "Mystery Person"])

    async def fake_identify(merchant_name: str) -> BusinessIdentificationResult:
        if merchant_name == "Decathlon":
            return BusinessIdentificationResult(
                identified=True,
                business=IdentifiedBusiness(business_name="Decathlon", description="Sports store"),
            )
        return BusinessIdentificationResult(identified=False, business=None)

    manager = BusinessIdentificationJobManager(identify_fn=fake_identify)
    main_module.app.dependency_overrides[get_business_job_manager] = lambda: manager

    status_before = client.get("/api/admin/business-identification/status").json()
    assert status_before["state"] == "idle"
    assert status_before["summary"]["pending_transactions"] == 3

    start_resp = client.post("/api/admin/business-identification/start")
    assert start_resp.status_code == 202

    final = None
    for _ in range(50):
        final = client.get("/api/admin/business-identification/status").json()
        if final["state"] == "completed":
            break
        time.sleep(0.02)

    assert final is not None and final["state"] == "completed"
    assert final["summary"]["pending_transactions"] == 0
    assert final["summary"]["identified_transactions"] == 2
    assert final["summary"]["unidentified_transactions"] == 1
    assert final["summary"]["known_businesses"] == 1

    businesses = client.get("/api/businesses").json()
    assert {b["business_name"] for b in businesses} == {"Unidentified", "Decathlon"}


def test_admin_start_returns_409_while_running_and_cancel_stops(client):
    _seed_transactions(["Slow Shop A", "Slow Shop B"])
    gate = threading.Event()

    async def slow_identify(merchant_name: str) -> BusinessIdentificationResult:
        await asyncio.to_thread(gate.wait)
        return BusinessIdentificationResult(identified=False, business=None)

    manager = BusinessIdentificationJobManager(identify_fn=slow_identify)
    main_module.app.dependency_overrides[get_business_job_manager] = lambda: manager

    assert client.post("/api/admin/business-identification/start").status_code == 202
    assert client.post("/api/admin/business-identification/start").status_code == 409

    cancel_resp = client.post("/api/admin/business-identification/cancel")
    assert cancel_resp.status_code == 200
    gate.set()

    st = None
    for _ in range(50):
        st = client.get("/api/admin/business-identification/status").json()
        if st["state"] in {"cancelled", "completed"}:
            break
        time.sleep(0.02)
    assert st is not None and st["state"] == "cancelled"
