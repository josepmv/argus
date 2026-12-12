from pathlib import Path

SAMPLE = (Path(__file__).parent / "fixtures" / "revolut_without_state.csv").read_bytes()
WITH_STATE_SAMPLE = (Path(__file__).parent / "fixtures" / "revolut_with_state.csv").read_bytes()
ACC = {"name": "Revolut Credit Card", "bank": "Revolut", "kind": "credit_card"}
CURRENT_ACC = {"name": "Revolut Current", "bank": "Revolut", "kind": "bank_account"}


def upload(client, path, account_id, content=SAMPLE, importer="revolut_csv"):
    return client.post(
        path,
        data={"account_id": account_id, "importer": importer},
        files={"file": ("revolut.csv", content, "text/csv")},
    )


def test_preview_saves_nothing(client):
    acc = client.post("/api/accounts", json=ACC).json()
    r = upload(client, "/api/imports/preview", acc["id"])
    assert r.status_code == 200
    body = r.json()
    assert (body["imported"], body["duplicates"], body["skipped"]) == (4, 0, 1)
    assert client.get(f"/api/transactions?account_id={acc['id']}").json() == []


def test_import_then_reimport_is_all_duplicates(client):
    acc = client.post("/api/accounts", json=ACC).json()
    first = upload(client, "/api/imports", acc["id"]).json()
    assert (first["imported"], first["duplicates"], first["skipped"]) == (4, 0, 1)
    rows = client.get(f"/api/transactions?account_id={acc['id']}").json()
    assert [t["description"] for t in rows] == ["Pine Street Gym", "Blue Harbor Cafe", "Lumen Bakery", "Northwind Grocery"]
    assert rows[2]["amount"] == "-18.25"
    assert rows[2]["account_id"] == acc["id"]
    second = upload(client, "/api/imports", acc["id"]).json()
    assert (second["imported"], second["duplicates"]) == (0, 4)
    assert len(client.get("/api/transactions").json()) == 4


def test_same_purchase_twice_in_one_file(client):
    acc = client.post("/api/accounts", json=ACC).json()
    line = SAMPLE.splitlines(keepends=True)[3]
    r = upload(client, "/api/imports", acc["id"], content=SAMPLE + line)
    assert r.status_code == 200
    assert (r.json()["imported"], r.json()["duplicates"]) == (4, 1)


def test_import_errors(client):
    acc = client.post("/api/accounts", json=ACC).json()
    assert upload(client, "/api/imports", 999).status_code == 404
    assert upload(client, "/api/imports", acc["id"], importer="nope").status_code == 404
    bad = upload(client, "/api/imports", acc["id"], content=b"Date,Amount\n")
    assert bad.status_code == 400
    assert "Missing columns" in bad.json()["detail"]
    assert client.get("/api/transactions").json() == []


def test_list_importers(client):
    assert client.get("/api/importers").json() == [{"name": "revolut_csv", "label": "Revolut (CSV)"}]


def test_import_with_state_csv(client):
    acc = client.post("/api/accounts", json=CURRENT_ACC).json()
    first = upload(client, "/api/imports", acc["id"], content=WITH_STATE_SAMPLE).json()
    assert (first["imported"], first["duplicates"], first["skipped"]) == (4, 0, 2)
    rows = client.get(f"/api/transactions?account_id={acc['id']}").json()
    assert [t["description"] for t in rows] == [
        "To EUR Savings Vault",
        "Meadow Coffee",
        "Money added via instant transfer",
        "Transfer to Alex Morgan",
    ]
    second = upload(client, "/api/imports", acc["id"], content=WITH_STATE_SAMPLE).json()
    assert (second["imported"], second["duplicates"], second["skipped"]) == (0, 4, 2)

