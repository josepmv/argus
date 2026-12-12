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


def test_transactions_page_shows_project_and_tags(client, ui_http):
    from pathlib import Path

    acc = client.post("/api/accounts", json=ACC).json()
    sample = (Path(__file__).parent / "fixtures" / "revolut_without_state.csv").read_bytes()
    client.post(
        "/api/imports",
        data={"account_id": acc["id"], "importer": "revolut_csv"},
        files={"file": ("r.csv", sample, "text/csv")},
    )
    proj = client.post("/api/projects", json={"name": "Holiday July 26"}).json()
    tag_rest = client.post("/api/tags", json={"name": "restaurant"}).json()
    tag_coffee = client.post("/api/tags", json={"name": "coffee"}).json()

    txs = client.get("/api/transactions").json()
    cafe = next(tx for tx in txs if tx["description"] == "Blue Harbor Cafe")
    r = client.patch(
        f"/api/transactions/{cafe['id']}",
        json={"project_id": proj["id"], "tag_ids": [tag_rest["id"], tag_coffee["id"]]},
    )
    assert r.status_code == 200

    resp = client.get("/transactions")
    assert resp.status_code == 200
    assert "Failed to load" not in resp.text
    assert "Project" in resp.text
    assert "Tags" in resp.text
    assert "Holiday July 26" in resp.text
    assert "restaurant" in resp.text
    assert "coffee" in resp.text


def test_open_assign_dialog_handles_newly_created_project_and_tags(client, ui_http):
    import asyncio
    from pathlib import Path
    from nicegui import Client, ui
    from argus.ui.transactions import open_assign_dialog

    acc = client.post("/api/accounts", json=ACC).json()
    sample = (Path(__file__).parent / "fixtures" / "revolut_without_state.csv").read_bytes()
    client.post(
        "/api/imports",
        data={"account_id": acc["id"], "importer": "revolut_csv"},
        files={"file": ("r.csv", sample, "text/csv")},
    )
    proj = client.post("/api/projects", json={"name": "Late Project"}).json()
    tag = client.post("/api/tags", json={"name": "late-tag"}).json()
    txs = client.get("/api/transactions").json()
    tx = client.patch(
        f"/api/transactions/{txs[0]['id']}",
        json={"project_id": proj["id"], "tag_ids": [tag["id"]]},
    ).json()

    # Simulate a transaction referencing a project/tag that didn't exist when the page first loaded,
    # plus a race where an assigned project/tag isn't in the fetched list.
    async def run() -> None:
        with Client(ui.page("/_test_assign_dialog")):
            dialog = await open_assign_dialog(tx, currency="EUR", on_saved=lambda: asyncio.sleep(0))
            assert dialog is not None
            # Also verify defensive fallback when tx has an ID not present in the DB (race condition)
            racy_tx = {
                **tx,
                "project_id": 99999,
                "project": {"id": 99999, "name": "Racy Project"},
                "tags": [{"id": 88888, "name": "racy-tag"}],
            }
            dialog2 = await open_assign_dialog(racy_tx, currency="EUR", on_saved=lambda: asyncio.sleep(0))
            assert dialog2 is not None

    client.portal.call(run)


def test_assign_dialog_save_inside_refreshable_does_not_fail_on_deleted_slot(client, ui_http):
    import asyncio
    from pathlib import Path
    from nicegui import Client, ui
    from argus.ui.transactions import open_assign_dialog

    acc = client.post("/api/accounts", json=ACC).json()
    sample = (Path(__file__).parent / "fixtures" / "revolut_without_state.csv").read_bytes()
    client.post(
        "/api/imports",
        data={"account_id": acc["id"], "importer": "revolut_csv"},
        files={"file": ("r.csv", sample, "text/csv")},
    )
    proj = client.post("/api/projects", json={"name": "Trip"}).json()
    tx = client.get("/api/transactions").json()[0]

    exceptions: list[Exception] = []

    async def run() -> None:
        from nicegui import app
        from nicegui.events import GenericEventArguments

        app.on_exception(exceptions.append)
        try:
            with Client(ui.page("/_test_assign_save")) as nicegui_client:
                holder: dict = {}

                @ui.refreshable
                async def refreshable_area() -> None:
                    holder["trigger"] = ui.label("table placeholder")

                await refreshable_area()

                state = {"dialog_open_during_on_saved": None}

                async def on_saved_check() -> None:
                    state["dialog_open_during_on_saved"] = dialog.value
                    await refreshable_area.refresh()

                # Open the dialog from inside the refreshable slot (just like a table row click)
                with holder["trigger"].parent_slot:
                    dialog = await open_assign_dialog(
                        tx,
                        currency="EUR",
                        on_saved=on_saved_check,
                    )

                assert dialog is not None
                save_btn = next(
                    el for el in dialog.descendants()
                    if isinstance(el, ui.button) and el.text == "Save"
                )
                project_select = next(
                    el for el in dialog.descendants()
                    if isinstance(el, ui.select) and el._props.get("label") == "Project"
                )
                project_select.set_value(proj["id"])

                click_listener = next(
                    listener for listener in save_btn._event_listeners.values()
                    if listener.type == "click"
                )
                event_args = GenericEventArguments(sender=save_btn, client=nicegui_client, args=None)
                with save_btn.parent_slot:
                    click_listener.handler(event_args)

                # Wait for the scheduled handler on NiceGUI's event loop to finish
                for _ in range(50):
                    if state["dialog_open_during_on_saved"] is not None and not dialog.value:
                        break
                    await asyncio.sleep(0.02)

                assert state["dialog_open_during_on_saved"] is True
                assert dialog.value is False
        finally:
            if exceptions.append in app._exception_handlers:
                app._exception_handlers.remove(exceptions.append)

    client.portal.call(run)

    assert exceptions == []
    updated = client.get(f"/api/transactions/{tx['id']}").json()
    assert updated["project_id"] == proj["id"]
