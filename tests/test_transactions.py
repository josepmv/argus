from datetime import datetime
from decimal import Decimal
import sqlite3

from sqlmodel import Session, SQLModel, create_engine, select
from sqlmodel.pool import StaticPool

from argus.db import create_db_engine, init_db
from argus.models import (
    Account,
    ImportResult,
    Project,
    Tag,
    Transaction,
    TransactionRead,
    TransactionTag,
    TransactionUpdate,
)


def test_transaction_project_and_tags_relations() -> None:
    engine = create_engine(
        "sqlite://",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    SQLModel.metadata.create_all(engine)

    with Session(engine) as session:
        account = Account(name="Revolut", bank="Revolut", kind="credit_card", currency="EUR")
        project = Project(name="Holiday July 26")
        tag_coffee = Tag(name="coffee")
        tag_restaurant = Tag(name="restaurant")
        session.add_all([account, project, tag_coffee, tag_restaurant])
        session.commit()
        session.refresh(account)
        session.refresh(project)
        session.refresh(tag_coffee)
        session.refresh(tag_restaurant)

        tx = Transaction(
            account_id=account.id,
            project_id=project.id,
            purchased_at=datetime(2026, 7, 2, 14, 10),
            description="Blue Harbor Cafe",
            amount=Decimal("-18.25"),
            tags=[tag_coffee, tag_restaurant],
        )
        session.add(tx)
        session.commit()
        tx_id = tx.id
        project_id = project.id

    with Session(engine) as session:
        loaded = session.get(Transaction, tx_id)
        assert loaded is not None
        assert loaded.project_id == project_id
        assert loaded.project is not None
        assert loaded.project.name == "Holiday July 26"
        assert {t.name for t in loaded.tags} == {"coffee", "restaurant"}

        dto = TransactionRead.model_validate(loaded)
        assert dto.project is not None
        assert dto.project.name == "Holiday July 26"
        assert len(dto.tags) == 2

    patch = TransactionUpdate(project_id=None, tag_ids=[1, 2])
    assert patch.model_fields_set == {"project_id", "tag_ids"}


def test_init_db_adds_project_id_and_transaction_tags_to_legacy_sqlite(tmp_path) -> None:
    db_file = tmp_path / "legacy_tx.db"
    conn = sqlite3.connect(db_file)
    conn.execute(
        "CREATE TABLE accounts (id INTEGER PRIMARY KEY, name VARCHAR NOT NULL UNIQUE, bank VARCHAR NOT NULL, kind VARCHAR NOT NULL, currency VARCHAR NOT NULL)"
    )
    conn.execute("CREATE TABLE project (id INTEGER PRIMARY KEY, name VARCHAR NOT NULL UNIQUE)")
    conn.execute("CREATE TABLE tag (id INTEGER PRIMARY KEY, name VARCHAR NOT NULL UNIQUE)")
    conn.execute(
        """
        CREATE TABLE transactions (
            id INTEGER PRIMARY KEY,
            account_id INTEGER REFERENCES accounts(id),
            purchased_at DATETIME NOT NULL,
            settled_at DATETIME,
            description VARCHAR NOT NULL,
            amount NUMERIC(12, 2) NOT NULL,
            fee NUMERIC(12, 2) NOT NULL
        )
        """
    )
    conn.execute("INSERT INTO accounts (id, name, bank, kind, currency) VALUES (1, 'Card', 'Bank', 'credit_card', 'EUR')")
    conn.execute("INSERT INTO tag (id, name) VALUES (1, 'coffee')")
    conn.execute(
        "INSERT INTO transactions (id, account_id, purchased_at, description, amount, fee) VALUES (1, 1, '2026-07-02 14:10:00', 'Cafe', -5.50, 0)"
    )
    conn.commit()
    conn.close()

    eng = create_db_engine(f"sqlite:///{db_file}")
    init_db(eng)
    init_db(eng)  # idempotent

    with Session(eng) as session:
        tx = session.exec(select(Transaction)).one()
        assert tx.project_id is None
        assert tx.tags == []

        session.add(TransactionTag(transaction_id=tx.id, tag_id=1))
        session.commit()
        session.refresh(tx)
        assert [t.name for t in tx.tags] == ["coffee"]


def test_import_result_serializes_unsaved_transaction() -> None:
    unsaved = Transaction(
        purchased_at=datetime(2026, 7, 2, 14, 10),
        description="Blue Harbor Cafe",
        amount=Decimal("-18.25"),
    )
    result = ImportResult(
        imported=1,
        duplicates=0,
        skipped=0,
        new_rows=[unsaved],
        duplicate_rows=[],
    )
    dumped = result.model_dump(mode="json")
    assert dumped["new_rows"][0]["description"] == "Blue Harbor Cafe"
    assert dumped["new_rows"][0]["project_id"] is None


def _seed_transactions(client):
    from pathlib import Path

    acc = client.post(
        "/api/accounts",
        json={"name": "Revolut Credit Card", "bank": "Revolut", "kind": "credit_card"},
    ).json()
    sample = (Path(__file__).parent / "fixtures" / "revolut_without_state.csv").read_bytes()
    client.post(
        "/api/imports",
        data={"account_id": acc["id"], "importer": "revolut_csv"},
        files={"file": ("revolut.csv", sample, "text/csv")},
    )
    txs = client.get("/api/transactions").json()
    return acc, txs


def test_list_and_get_transaction_include_project_and_tags(client) -> None:
    _, txs = _seed_transactions(client)
    assert len(txs) == 4
    first = txs[0]
    assert first["project_id"] is None
    assert first["project"] is None
    assert first["tags"] == []

    got = client.get(f"/api/transactions/{first['id']}")
    assert got.status_code == 200
    assert got.json() == first

    assert client.get("/api/transactions/9999").status_code == 404


def test_patch_transaction_assign_update_and_clear(client) -> None:
    _, txs = _seed_transactions(client)
    tx_id = txs[0]["id"]
    proj = client.post("/api/projects", json={"name": "Holiday July 26"}).json()
    tag_rest = client.post("/api/tags", json={"name": "restaurant"}).json()
    tag_coffee = client.post("/api/tags", json={"name": "Coffee"}).json()

    # Assign project and tags (with duplicate ID and unsorted order)
    r = client.patch(
        f"/api/transactions/{tx_id}",
        json={"project_id": proj["id"], "tag_ids": [tag_rest["id"], tag_coffee["id"], tag_rest["id"]]},
    )
    assert r.status_code == 200
    body = r.json()
    assert body["project_id"] == proj["id"]
    assert body["project"]["name"] == "Holiday July 26"
    assert [t["name"] for t in body["tags"]] == ["Coffee", "restaurant"]

    # Empty patch is a no-op
    noop = client.patch(f"/api/transactions/{tx_id}", json={})
    assert noop.status_code == 200
    assert noop.json() == body

    # Clear only project -> preserves tags
    cleared_proj = client.patch(f"/api/transactions/{tx_id}", json={"project_id": None})
    assert cleared_proj.status_code == 200
    assert cleared_proj.json()["project_id"] is None
    assert cleared_proj.json()["project"] is None
    assert [t["name"] for t in cleared_proj.json()["tags"]] == ["Coffee", "restaurant"]

    # Re-assign project, then clear only tags -> preserves project
    client.patch(f"/api/transactions/{tx_id}", json={"project_id": proj["id"]})
    cleared_tags = client.patch(f"/api/transactions/{tx_id}", json={"tag_ids": []})
    assert cleared_tags.status_code == 200
    assert cleared_tags.json()["project_id"] == proj["id"]
    assert cleared_tags.json()["tags"] == []


def test_patch_transaction_validation_errors(client) -> None:
    _, txs = _seed_transactions(client)
    tx_id = txs[0]["id"]
    tag = client.post("/api/tags", json={"name": "coffee"}).json()
    client.patch(f"/api/transactions/{tx_id}", json={"tag_ids": [tag["id"]]})

    assert client.patch("/api/transactions/9999", json={"project_id": None}).status_code == 404
    assert client.patch(f"/api/transactions/{tx_id}", json={"project_id": 9999}).status_code == 404
    assert client.patch(f"/api/transactions/{tx_id}", json={"tag_ids": [tag["id"], 9999]}).status_code == 404
    assert client.patch(f"/api/transactions/{tx_id}", json={"tag_ids": None}).status_code == 400

    # Existing tags unchanged after failed update
    after = client.get(f"/api/transactions/{tx_id}").json()
    assert [t["id"] for t in after["tags"]] == [tag["id"]]


def test_list_transactions_filter_by_project_and_tag(client) -> None:
    acc, txs = _seed_transactions(client)
    p1 = client.post("/api/projects", json={"name": "Holiday"}).json()
    p2 = client.post("/api/projects", json={"name": "Home"}).json()
    t1 = client.post("/api/tags", json={"name": "coffee"}).json()
    t2 = client.post("/api/tags", json={"name": "groceries"}).json()

    client.patch(f"/api/transactions/{txs[0]['id']}", json={"project_id": p1["id"], "tag_ids": [t1["id"]]})
    client.patch(f"/api/transactions/{txs[1]['id']}", json={"project_id": p1["id"], "tag_ids": [t1["id"], t2["id"]]})
    client.patch(f"/api/transactions/{txs[2]['id']}", json={"project_id": p2["id"], "tag_ids": [t2["id"]]})

    by_proj = client.get(f"/api/transactions?project_id={p1['id']}").json()
    assert {t["id"] for t in by_proj} == {txs[0]["id"], txs[1]["id"]}

    by_tag = client.get(f"/api/transactions?tag_id={t2['id']}").json()
    assert {t["id"] for t in by_tag} == {txs[1]["id"], txs[2]["id"]}

    combined = client.get(
        f"/api/transactions?account_id={acc['id']}&project_id={p1['id']}&tag_id={t2['id']}"
    ).json()
    assert [t["id"] for t in combined] == [txs[1]["id"]]


def test_delete_project_and_tag_unassign_from_transactions(client) -> None:
    _, txs = _seed_transactions(client)
    tx_id = txs[0]["id"]
    proj = client.post("/api/projects", json={"name": "Holiday"}).json()
    t1 = client.post("/api/tags", json={"name": "coffee"}).json()
    t2 = client.post("/api/tags", json={"name": "restaurant"}).json()

    client.patch(
        f"/api/transactions/{tx_id}",
        json={"project_id": proj["id"], "tag_ids": [t1["id"], t2["id"]]},
    )

    assert client.delete(f"/api/projects/{proj['id']}").status_code == 204
    after_proj_del = client.get(f"/api/transactions/{tx_id}").json()
    assert after_proj_del["project_id"] is None
    assert after_proj_del["project"] is None
    assert [t["id"] for t in after_proj_del["tags"]] == [t1["id"], t2["id"]]

    assert client.delete(f"/api/tags/{t1['id']}").status_code == 204
    after_tag_del = client.get(f"/api/transactions/{tx_id}").json()
    assert [t["id"] for t in after_tag_del["tags"]] == [t2["id"]]
