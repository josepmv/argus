from collections.abc import Awaitable, Callable
from decimal import Decimal

from nicegui import ui

from argus.ui.client import api_request
from argus.ui.layout import render_header

ALL_ACCOUNTS = 0

COLUMNS = [
    {"name": "purchased_at", "label": "Purchased", "field": "purchased_at", "align": "left", "sortable": True},
    {"name": "settled_at", "label": "Settled", "field": "settled_at", "align": "left"},
    {"name": "description", "label": "Description", "field": "description", "align": "left"},
    {"name": "business", "label": "Business", "field": "business", "align": "left", "sortable": True},
    {"name": "amount", "label": "Amount", "field": "amount", "align": "right"},
    {"name": "fee", "label": "Fee", "field": "fee", "align": "right"},
    {"name": "project", "label": "Project", "field": "project", "align": "left"},
    {"name": "tags", "label": "Tags", "field": "tags", "align": "left"},
    {"name": "actions", "label": "", "field": "actions", "align": "right"},
]


def _when(value: str | None) -> str:
    return value.replace("T", " ")[:16] if value else ""


def _money(value: str, currency: str) -> str:
    return f"{Decimal(value):.2f} {currency}".strip()


def _business_label(tx: dict, business_by_id: dict[int, dict]) -> str:
    biz_id = tx.get("business_id")
    if biz_id is None:
        return "—"
    biz = business_by_id.get(biz_id)
    if biz is None:
        return "—"
    if biz.get("unidentified"):
        return f"{biz['business_name']} (Unidentified)"
    return biz["business_name"]


async def open_assign_dialog(
    tx: dict,
    *,
    currency: str,
    on_saved: Callable[[], Awaitable[None]],
) -> ui.dialog | None:
    try:
        projects = await api_request("GET", "/api/projects")
        tags = await api_request("GET", "/api/tags")
    except Exception as exc:
        ui.notify(f"Failed to load projects or tags: {exc}", type="negative")
        return None

    project_options = {p["id"]: p["name"] for p in projects}
    assigned_project = tx.get("project")
    if assigned_project and assigned_project["id"] not in project_options:
        project_options[assigned_project["id"]] = assigned_project["name"]

    tag_options = {t["id"]: t["name"] for t in tags}
    for assigned_tag in tx.get("tags", []):
        if assigned_tag["id"] not in tag_options:
            tag_options[assigned_tag["id"]] = assigned_tag["name"]

    saving = False
    with ui.context.client.layout, ui.dialog() as dialog, ui.card().classes("w-96"):
        ui.label("Assign Transaction").classes("text-lg font-semibold")
        ui.label(
            f"{tx['description']} · {_money(tx['amount'], currency)} · {_when(tx['purchased_at'])}"
        ).classes("text-sm text-gray-600")

        project_select = ui.select(
            project_options,
            label="Project",
            value=tx.get("project_id"),
            clearable=True,
        ).classes("w-full")
        tags_select = ui.select(
            tag_options,
            label="Tags",
            value=[t["id"] for t in tx.get("tags", [])],
            multiple=True,
        ).props("use-chips").classes("w-full")

        async def save() -> None:
            nonlocal saving
            if saving:
                return
            saving = True
            save_btn.disable()
            try:
                await api_request(
                    "PATCH",
                    f"/api/transactions/{tx['id']}",
                    json={
                        "project_id": project_select.value,
                        "tag_ids": list(tags_select.value or []),
                    },
                )
                await on_saved()
            except Exception as exc:
                saving = False
                save_btn.enable()
                ui.notify(str(exc), type="negative")
                return
            ui.notify("Transaction updated", type="positive")
            dialog.close()

        with ui.row().classes("w-full justify-end gap-2 mt-2"):
            ui.button("Cancel", on_click=dialog.close).props("flat")
            save_btn = ui.button("Save", on_click=save)

    dialog.on("hide", dialog.delete)
    dialog.open()
    return dialog


async def render_transactions_page() -> None:
    render_header("transactions")

    with ui.column().classes("w-full max-w-6xl mx-auto p-6 gap-4"):
        ui.label("Transactions").classes("text-2xl font-bold")

        try:
            accounts = await api_request("GET", "/api/accounts")
        except Exception as exc:
            ui.label(f"Failed to load accounts: {exc}").classes("text-red-600")
            return

        currency_by_account = {a["id"]: a["currency"] for a in accounts}

        options = {ALL_ACCOUNTS: "All accounts"} | {a["id"]: a["name"] for a in accounts}
        account_select = ui.select(options, label="Account", value=ALL_ACCOUNTS).classes("w-full")

        @ui.refreshable
        async def transactions_table() -> None:
            params = {} if account_select.value == ALL_ACCOUNTS else {"account_id": account_select.value}
            try:
                transactions = await api_request("GET", "/api/transactions", params=params)
                businesses = await api_request("GET", "/api/businesses")
            except Exception as exc:
                ui.label(f"Failed to load transactions: {exc}").classes("text-red-600")
                return
            if not transactions:
                ui.label("No transactions yet.").classes("text-gray-400 italic")
                return
            business_by_id = {b["id"]: b for b in businesses}
            tx_by_id = {tx["id"]: tx for tx in transactions}
            rows = [
                {
                    "id": tx["id"],
                    "purchased_at": _when(tx["purchased_at"]),
                    "settled_at": _when(tx["settled_at"]),
                    "description": tx["description"],
                    "business": _business_label(tx, business_by_id),
                    "amount": _money(tx["amount"], currency_by_account.get(tx["account_id"], "")),
                    "fee": _money(tx["fee"], currency_by_account.get(tx["account_id"], "")),
                    "project": tx["project"]["name"] if tx.get("project") else "",
                    "tags": [t["name"] for t in tx.get("tags", [])],
                }
                for tx in transactions
            ]
            table = ui.table(columns=COLUMNS, rows=rows, row_key="id", pagination=50).classes("w-full")
            table.add_slot(
                "body-cell-tags",
                """
                <q-td :props="props">
                    <q-badge v-for="tag in props.value" :key="tag" color="blue-2" text-color="blue-10" class="q-mr-xs">
                        {{ tag }}
                    </q-badge>
                </q-td>
                """,
            )
            table.add_slot(
                "body-cell-actions",
                """
                <q-td :props="props">
                    <q-btn flat round dense icon="edit" @click="$parent.$emit('edit-tx', props.row.id)" />
                </q-td>
                """,
            )

            async def handle_edit(e) -> None:
                tx = tx_by_id.get(e.args)
                if tx is None:
                    return
                await open_assign_dialog(
                    tx,
                    currency=currency_by_account.get(tx["account_id"], ""),
                    on_saved=transactions_table.refresh,
                )

            table.on("edit-tx", handle_edit)

        account_select.on_value_change(transactions_table.refresh)
        await transactions_table()


def register_transactions_page() -> None:
    @ui.page("/transactions")
    async def transactions_page() -> None:
        await render_transactions_page()
