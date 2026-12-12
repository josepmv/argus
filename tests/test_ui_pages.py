ACC = {"name": "Revolut Credit Card", "bank": "Revolut", "kind": "credit_card"}


def test_accounts_page_renders(client, ui_http):
    empty = client.get("/accounts")
    assert empty.status_code == 200
    assert "No accounts yet" in empty.text
    assert "Failed to load" not in empty.text
    client.post("/api/accounts", json=ACC)
    page = client.get("/accounts").text
    assert "Revolut Credit Card" in page
    assert "Revolut · Credit card · EUR" in page


def test_import_page_without_accounts(client, ui_http):
    r = client.get("/import")
    assert r.status_code == 200
    assert "No accounts yet" in r.text


def test_import_page_with_account(client, ui_http):
    client.post("/api/accounts", json=ACC)
    r = client.get("/import").text
    assert "Revolut Credit Card" in r
    assert "Revolut (CSV)" in r
    assert "Failed to load" not in r


def test_transactions_page_lists_imported(client, ui_http):
    from pathlib import Path

    acc = client.post("/api/accounts", json=ACC).json()
    assert "No transactions yet" in client.get("/transactions").text
    sample = (Path(__file__).parent / "fixtures" / "revolut_without_state.csv").read_bytes()
    client.post(
        "/api/imports",
        data={"account_id": acc["id"], "importer": "revolut_csv"},
        files={"file": ("r.csv", sample, "text/csv")},
    )
    page = client.get("/transactions").text
    assert "Blue Harbor Cafe" in page
    assert "-18.25" in page


def test_admin_page_renders_summary_and_controls(client, ui_http):
    resp = client.get("/admin")
    assert resp.status_code == 200
    assert "Business Identification" in resp.text
    assert "Run Business Identification" in resp.text
    assert "Pending" in resp.text
    assert "Failed to load" not in resp.text


def test_transactions_page_shows_business_column(client, ui_http):
    from datetime import datetime
    from decimal import Decimal

    import argus.main as main_module
    from argus.db import get_session_factory
    from argus.models import Business, Transaction

    acc = client.post("/api/accounts", json=ACC).json()
    factory = main_module.app.dependency_overrides[get_session_factory]()
    with factory() as s:
        biz = Business(business_name="Decathlon Official", description="Sports", unidentified=False)
        unk = Business(business_name="Random Person", merchant_name="random person", unidentified=True)
        s.add(biz)
        s.add(unk)
        s.commit()
        s.refresh(biz)
        s.refresh(unk)
        s.add(
            Transaction(
                account_id=acc["id"],
                purchased_at=datetime(2026, 3, 1, 10, 0),
                description="Decathlon",
                amount=Decimal("-20.00"),
                business_id=biz.id,
            )
        )
        s.add(
            Transaction(
                account_id=acc["id"],
                purchased_at=datetime(2026, 3, 2, 10, 0),
                description="Random Person",
                amount=Decimal("-15.00"),
                business_id=unk.id,
            )
        )
        s.add(
            Transaction(
                account_id=acc["id"],
                purchased_at=datetime(2026, 3, 3, 10, 0),
                description="Pending Shop",
                amount=Decimal("-5.00"),
                business_id=None,
            )
        )
        s.commit()

    page = client.get("/transactions").text
    assert "Decathlon Official" in page
    assert "Random Person (Unidentified)" in page
    assert "—" in page


def test_businesses_page_renders_identified_and_unidentified(client, ui_http):
    empty = client.get("/businesses")
    assert empty.status_code == 200
    assert "No businesses yet" in empty.text
    assert "Failed to load" not in empty.text

    client.post(
        "/api/businesses",
        json={"business_name": "Blue Harbor Cafe", "location": "Barcelona", "description": "Coffee shop"},
    )
    client.post(
        "/api/businesses",
        json={"business_name": "Jesus Munoz Vidal", "unidentified": True},
    )
    page = client.get("/businesses").text
    assert "Blue Harbor Cafe" in page
    assert "Barcelona" in page
    assert "Jesus Munoz Vidal" in page
    assert "Unidentified" in page
