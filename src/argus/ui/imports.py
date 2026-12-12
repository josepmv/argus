from nicegui import events, ui

from argus.ui.client import api_request
from argus.ui.layout import render_header

PREVIEW_COLUMNS = [
    {"name": "purchased_at", "label": "Purchased", "field": "purchased_at", "align": "left"},
    {"name": "description", "label": "Description", "field": "description", "align": "left"},
    {"name": "amount", "label": "Amount", "field": "amount", "align": "right"},
    {"name": "status", "label": "Status", "field": "status", "align": "left"},
]


def _summary(result: dict, *, done: bool) -> str:
    first = "imported" if done else "new"
    return f"{result['imported']} {first}, {result['duplicates']} duplicates, {result['skipped']} skipped"


def _preview_rows(result: dict) -> list[dict]:
    def row(tx: dict, status: str) -> dict:
        return {
            "purchased_at": tx["purchased_at"].replace("T", " ")[:16],
            "description": tx["description"],
            "amount": tx["amount"],
            "status": status,
        }

    rows = [row(tx, "New") for tx in result["new_rows"]] + [row(tx, "Duplicate") for tx in result["duplicate_rows"]]
    for index, item in enumerate(rows):
        item["key"] = index
    return rows


async def render_import_page() -> None:
    render_header("import")

    with ui.column().classes("w-full max-w-3xl mx-auto p-6 gap-4"):
        ui.label("Import").classes("text-2xl font-bold")

        try:
            accounts = await api_request("GET", "/api/accounts")
            importers = await api_request("GET", "/api/importers")
        except Exception as exc:
            ui.label(f"Failed to load accounts: {exc}").classes("text-red-600")
            return

        if not accounts:
            with ui.row().classes("items-center gap-2"):
                ui.label("No accounts yet.").classes("text-gray-400 italic")
                ui.link("Add one on the Accounts page", "/accounts")
            return

        account_select = ui.select(
            {a["id"]: a["name"] for a in accounts}, label="Account", value=accounts[0]["id"]
        ).classes("w-full")
        importer_select = ui.select(
            {i["name"]: i["label"] for i in importers}, label="Format", value=importers[0]["name"] if importers else None
        ).classes("w-full")

        # The uploaded file stays in memory between preview and import.
        state: dict = {"name": None, "content": None}

        def form_data() -> dict:
            return {
                "data": {"account_id": account_select.value, "importer": importer_select.value},
                "files": {"file": (state["name"], state["content"], "text/csv")},
            }

        def clear_preview() -> None:
            state["name"] = state["content"] = None
            preview.refresh(None)
            upload.reset()

        @ui.refreshable
        def preview(result: dict | None) -> None:
            if result is None:
                return
            ui.label(_summary(result, done=False)).classes("text-base font-semibold")
            table = ui.table(columns=PREVIEW_COLUMNS, rows=_preview_rows(result), row_key="key").classes("w-full")
            table.add_slot(
                "body-cell-status",
                '<q-td :props="props" :class="props.value === \'Duplicate\' ? \'text-gray-400\' : \'\'">'
                "{{ props.value }}</q-td>",
            )
            with ui.row().classes("gap-2"):
                import_btn = ui.button("Import", icon="file_download", on_click=lambda: run_import(import_btn))
                if result["imported"] == 0:
                    import_btn.disable()
                ui.button("Cancel", on_click=clear_preview).props("flat")

        async def run_preview() -> None:
            if state["content"] is None:
                return
            try:
                result = await api_request("POST", "/api/imports/preview", **form_data())
                preview.refresh(result)
            except Exception as exc:
                clear_preview()  # also resets the upload box so another file can be picked
                ui.notify(str(exc), type="negative")

        async def run_import(button: ui.button) -> None:
            button.disable()
            try:
                result = await api_request("POST", "/api/imports", **form_data())
                ui.notify(_summary(result, done=True), type="positive")
                clear_preview()
            except Exception as exc:
                ui.notify(str(exc), type="negative")
                button.enable()

        async def handle_upload(e: events.UploadEventArguments) -> None:
            state["name"] = e.file.name
            state["content"] = await e.file.read()
            await run_preview()

        upload = ui.upload(label="CSV file", auto_upload=True, max_files=1, on_upload=handle_upload).props(
            'accept=".csv"'
        ).classes("w-full")
        account_select.on_value_change(run_preview)
        importer_select.on_value_change(run_preview)

        preview(None)


def register_import_page() -> None:
    @ui.page("/import")
    async def import_page() -> None:
        await render_import_page()
