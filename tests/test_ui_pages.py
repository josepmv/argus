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
