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


async def render_transactions_page() -> None:
    render_header("transactions")

    with ui.column().classes("w-full max-w-4xl mx-auto p-6 gap-4"):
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
            rows = [
                {
                    "id": tx["id"],
                    "purchased_at": _when(tx["purchased_at"]),
                    "settled_at": _when(tx["settled_at"]),
                    "description": tx["description"],
                    "business": _business_label(tx, business_by_id),
                    "amount": _money(tx["amount"], currency_by_account.get(tx["account_id"], "")),
                    "fee": _money(tx["fee"], currency_by_account.get(tx["account_id"], "")),
                }
                for tx in transactions
            ]
            ui.table(columns=COLUMNS, rows=rows, row_key="id", pagination=50).classes("w-full")

        account_select.on_value_change(transactions_table.refresh)
        await transactions_table()


def register_transactions_page() -> None:
    @ui.page("/transactions")
    async def transactions_page() -> None:
        await render_transactions_page()
