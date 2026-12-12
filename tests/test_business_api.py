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
from argus.models import Transaction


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


def test_list_businesses_empty_initially(client):
    resp = client.get("/api/businesses")
    assert resp.status_code == 200
    assert resp.json() == []


def test_admin_start_runs_job_and_creates_identified_and_unidentified_businesses(client):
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
    by_name = {b["business_name"]: b for b in businesses}
    assert set(by_name) == {"Decathlon", "Mystery Person"}
    assert by_name["Decathlon"]["unidentified"] is False
    assert by_name["Mystery Person"]["unidentified"] is True

    # Manually identify "Mystery Person" via PATCH
    patched = client.patch(
        f"/api/businesses/{by_name['Mystery Person']['id']}",
        json={"business_name": "Local Plumber", "description": "Plumbing service", "unidentified": False},
    )
    assert patched.status_code == 200
    assert patched.json()["unidentified"] is False

    after_manual = client.get("/api/admin/business-identification/status").json()
    assert after_manual["summary"]["identified_transactions"] == 3
    assert after_manual["summary"]["unidentified_transactions"] == 0
    assert after_manual["summary"]["known_businesses"] == 2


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


def test_business_crud_and_delete_refused_with_transactions(client):
    created = client.post(
        "/api/businesses",
        json={
            "business_name": "Blue Harbor Cafe",
            "location": "Barcelona, Spain",
            "coordinates": "41.3851,2.1734",
            "web": "https://blueharbor.example",
            "description": "Specialty coffee shop",
        },
    )
    assert created.status_code == 201
    biz = created.json()
    assert biz["business_name"] == "Blue Harbor Cafe"
    assert biz["unidentified"] is False

    # Duplicate name -> 409
    assert client.post("/api/businesses", json={"business_name": "blue harbor cafe"}).status_code == 409

    # Get & Patch
    assert client.get(f"/api/businesses/{biz['id']}").json()["web"] == "https://blueharbor.example"
    updated = client.patch(
        f"/api/businesses/{biz['id']}",
        json={"business_name": "Blue Harbor Roasters", "location": "Madrid, Spain"},
    )
    assert updated.status_code == 200
    assert updated.json()["business_name"] == "Blue Harbor Roasters"
    assert updated.json()["description"] == "Specialty coffee shop"

    # Link a transaction -> DELETE refused with 409
    factory = main_module.app.dependency_overrides[get_session_factory]()
    with factory() as session:
        session.add(
            Transaction(
                account_id=1,
                purchased_at=datetime(2026, 4, 1, 10, 0),
                description="Blue Harbor",
                amount=Decimal("-10.00"),
                business_id=biz["id"],
            )
        )
        session.commit()
    assert client.delete(f"/api/businesses/{biz['id']}").status_code == 409

    # Unreferenced business can be deleted
    other = client.post("/api/businesses", json={"business_name": "Temp Shop"}).json()
    assert client.delete(f"/api/businesses/{other['id']}").status_code == 204
    assert client.get(f"/api/businesses/{other['id']}").status_code == 404
