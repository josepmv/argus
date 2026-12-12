from nicegui import ui

from argus.ui.client import api_request
from argus.ui.layout import render_header

ENDPOINT = "/api/accounts"
KIND_LABELS = {"credit_card": "Credit card", "bank_account": "Bank account"}
CURRENCIES = ["EUR", "USD", "GBP"]


def _summary(account: dict) -> str:
    kind = KIND_LABELS.get(account["kind"], account["kind"])
    return f"{account['bank']} · {kind} · {account['currency']}"


async def render_accounts_page() -> None:
    render_header("accounts")

    with ui.column().classes("w-full max-w-2xl mx-auto p-6 gap-4"):
        ui.label("Accounts").classes("text-2xl font-bold")

        def open_form_dialog(account: dict | None = None) -> None:
            """Add (account is None) or edit an account."""
            saving = False
            editing = account is not None
            with ui.dialog() as dialog, ui.card().classes("w-96"):
                ui.label("Edit account" if editing else "Add account").classes("text-lg font-semibold")
                name_input = ui.input("Name", value=account["name"] if editing else "").props("autofocus").classes("w-full")
                bank_input = ui.input("Bank", value=account["bank"] if editing else "").classes("w-full")
                kind_select = ui.select(
                    KIND_LABELS, label="Kind", value=account["kind"] if editing else "credit_card"
                ).classes("w-full")
                currency_options = sorted(set(CURRENCIES) | ({account["currency"]} if editing else set()))
                currency_select = ui.select(
                    currency_options, label="Currency", value=account["currency"] if editing else "EUR"
                ).classes("w-full")

                async def save() -> None:
                    nonlocal saving
                    if saving:
                        return
                    payload = {
                        "name": (name_input.value or "").strip(),
                        "bank": (bank_input.value or "").strip(),
                        "kind": kind_select.value,
                        "currency": currency_select.value,
                    }
                    if not payload["name"]:
                        ui.notify("Account name cannot be empty", type="warning")
                        return
                    saving = True
                    save_btn.disable()
                    try:
                        if editing:
                            await api_request("PATCH", f"{ENDPOINT}/{account['id']}", json=payload)
                        else:
                            await api_request("POST", ENDPOINT, json=payload)
                        dialog.close()
                        await accounts_list.refresh()
                        ui.notify("Account updated" if editing else "Account added", type="positive")
                    except Exception as exc:
                        ui.notify(str(exc), type="negative")
                    finally:
                        saving = False
                        save_btn.enable()

                with ui.row().classes("w-full justify-end gap-2 mt-2"):
                    ui.button("Cancel", on_click=dialog.close).props("flat")
                    save_btn = ui.button("Save", on_click=save)

            dialog.on("hide", dialog.delete)
            dialog.open()

        def open_delete_dialog(account: dict) -> None:
            deleting = False
            with ui.dialog() as dialog, ui.card().classes("w-96"):
                ui.label("Delete account").classes("text-lg font-semibold")
                ui.label(f"Delete '{account['name']}'?").classes("text-gray-600")

                async def confirm_delete() -> None:
                    nonlocal deleting
                    if deleting:
                        return
                    deleting = True
                    delete_btn.disable()
                    try:
                        await api_request("DELETE", f"{ENDPOINT}/{account['id']}")
                        dialog.close()
                        await accounts_list.refresh()
                        ui.notify("Account deleted", type="positive")
                    except Exception as exc:
                        ui.notify(str(exc), type="negative")
                    finally:
                        deleting = False
                        delete_btn.enable()

                with ui.row().classes("w-full justify-end gap-2 mt-2"):
                    ui.button("Cancel", on_click=dialog.close).props("flat")
                    delete_btn = ui.button("Delete", color="negative", on_click=confirm_delete)

            dialog.on("hide", dialog.delete)
            dialog.open()

        @ui.refreshable
        async def accounts_list() -> None:
            try:
                accounts = await api_request("GET", ENDPOINT)
            except Exception as exc:
                ui.label(f"Failed to load accounts: {exc}").classes("text-red-600")
                return

            if not accounts:
                ui.label("No accounts yet. Add one above!").classes("text-gray-400 italic")
                return

            with ui.card().classes("w-full p-0 divide-y"):
                for account in accounts:
                    with ui.row().classes("w-full items-center justify-between px-4 py-2.5"):
                        with ui.column().classes("gap-0"):
                            ui.label(account["name"]).classes("text-base")
                            ui.label(_summary(account)).classes("text-sm text-gray-500")
                        with ui.row().classes("items-center gap-1"):
                            ui.button(
                                icon="edit", on_click=lambda _e, a=account: open_form_dialog(a)
                            ).props("flat round dense").tooltip("Edit account")
                            ui.button(
                                icon="delete", color="negative", on_click=lambda _e, a=account: open_delete_dialog(a)
                            ).props("flat round dense").tooltip("Delete account")

        ui.button("Add account", icon="add", on_click=lambda: open_form_dialog())

        await accounts_list()


def register_accounts_page() -> None:
    @ui.page("/accounts")
    async def accounts_page() -> None:
        await render_accounts_page()
