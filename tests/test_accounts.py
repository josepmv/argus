ACC = {"name": "Revolut Credit Card", "bank": "Revolut", "kind": "credit_card", "currency": "eur"}


def test_account_crud(client):
    assert client.get("/api/accounts").json() == []
    r = client.post("/api/accounts", json={**ACC, "name": "  Revolut Credit Card  "})
    assert r.status_code == 201
    acc = r.json()
    assert acc == {
        "id": acc["id"],
        "name": "Revolut Credit Card",
        "bank": "Revolut",
        "kind": "credit_card",
        "currency": "EUR",
    }
    client.post("/api/accounts", json={**ACC, "name": "abanca"})
    assert [a["name"] for a in client.get("/api/accounts").json()] == ["abanca", "Revolut Credit Card"]
    assert client.get(f"/api/accounts/{acc['id']}").json() == acc
    upd = client.patch(f"/api/accounts/{acc['id']}", json={**ACC, "name": "Revolut CC", "kind": "bank_account"})
    assert upd.status_code == 200
    assert upd.json()["name"] == "Revolut CC"
    assert upd.json()["kind"] == "bank_account"
    assert client.delete(f"/api/accounts/{acc['id']}").status_code == 204
    assert client.get(f"/api/accounts/{acc['id']}").status_code == 404


def test_account_validation(client):
    assert client.post("/api/accounts", json={**ACC, "name": "   "}).status_code == 400
    assert client.post("/api/accounts", json={**ACC, "kind": "loan"}).status_code == 422
    assert client.post("/api/accounts", json={**ACC, "currency": "EURO"}).status_code == 422
    client.post("/api/accounts", json=ACC)
    assert client.post("/api/accounts", json={**ACC, "name": "REVOLUT credit card"}).status_code == 409
    assert client.patch("/api/accounts/999", json=ACC).status_code == 404


def test_delete_account_with_transactions_is_refused(client):
    from datetime import datetime
    from decimal import Decimal

    from sqlmodel import select

    from argus.db import get_session
    from argus.main import app
    from argus.models import Transaction

    acc = client.post("/api/accounts", json=ACC).json()
    session = next(app.dependency_overrides[get_session]())
    session.add(
        Transaction(
            account_id=acc["id"],
            purchased_at=datetime(2026, 3, 1, 13, 5, 42),
            description="Lumen Bakery",
            amount=Decimal("-18.25"),
        )
    )
    session.commit()
    r = client.delete(f"/api/accounts/{acc['id']}")
    assert r.status_code == 409
    assert "1 transactions" in r.json()["detail"]
    assert len(session.exec(select(Transaction)).all()) == 1
