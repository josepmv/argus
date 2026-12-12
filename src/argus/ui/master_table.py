from nicegui import ui

from argus.ui.client import api_request
from argus.ui.layout import render_header


async def render_master_table_page(*, active: str, title: str, singular: str, endpoint: str) -> None:
    render_header(active)

    with ui.column().classes("w-full max-w-2xl mx-auto p-6 gap-4"):
        ui.label(title).classes("text-2xl font-bold")

        def open_edit_dialog(item_id: int, current_name: str) -> None:
            saving = False
            with ui.dialog() as dialog, ui.card().classes("w-96"):
                ui.label(f"Rename {singular}").classes("text-lg font-semibold")
                name_input = ui.input("Name", value=current_name).props("autofocus").classes("w-full")

                async def save() -> None:
                    nonlocal saving
                    if saving:
                        return
                    new_name = (name_input.value or "").strip()
                    if not new_name:
                        ui.notify(f"{singular} name cannot be empty", type="warning")
                        return
                    saving = True
                    save_btn.disable()
                    try:
                        await api_request("PATCH", f"{endpoint}/{item_id}", json={"name": new_name})
                        dialog.close()
                        await items_list.refresh()
                        ui.notify(f"{singular} updated", type="positive")
                    except Exception as exc:
                        ui.notify(str(exc), type="negative")
                    finally:
                        saving = False
                        save_btn.enable()

                name_input.on("keydown.enter", save)
                with ui.row().classes("w-full justify-end gap-2 mt-2"):
                    ui.button("Cancel", on_click=dialog.close).props("flat")
                    save_btn = ui.button("Save", on_click=save)

            dialog.on("hide", dialog.delete)
            dialog.open()

        def open_delete_dialog(item_id: int, item_name: str) -> None:
            deleting = False
            with ui.dialog() as dialog, ui.card().classes("w-96"):
                ui.label(f"Delete {singular}").classes("text-lg font-semibold")
                ui.label(f"Delete '{item_name}'?").classes("text-gray-600")

                async def confirm_delete() -> None:
                    nonlocal deleting
                    if deleting:
                        return
                    deleting = True
                    delete_btn.disable()
                    try:
                        await api_request("DELETE", f"{endpoint}/{item_id}")
                        dialog.close()
                        await items_list.refresh()
                        ui.notify(f"{singular} deleted", type="positive")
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
        async def items_list() -> None:
            try:
                items = await api_request("GET", endpoint)
            except Exception as exc:
                ui.label(f"Failed to load {title.lower()}: {exc}").classes("text-red-600")
                return

            if not items:
                ui.label(f"No {title.lower()} yet. Add one above!").classes("text-gray-400 italic")
                return

            with ui.card().classes("w-full p-0 divide-y"):
                for item in items:
                    item_id = item["id"]
                    item_name = item["name"]
                    with ui.row().classes("w-full items-center justify-between px-4 py-2.5"):
                        ui.label(item_name).classes("text-base")
                        with ui.row().classes("items-center gap-1"):
                            ui.button(
                                icon="edit",
                                on_click=lambda _e, iid=item_id, name=item_name: open_edit_dialog(iid, name),
                            ).props("flat round dense").tooltip(f"Rename {singular.lower()}")
                            ui.button(
                                icon="delete",
                                color="negative",
                                on_click=lambda _e, iid=item_id, name=item_name: open_delete_dialog(iid, name),
                            ).props("flat round dense").tooltip(f"Delete {singular.lower()}")

        adding = False

        async def add_item() -> None:
            nonlocal adding
            if adding:
                return
            name = (add_input.value or "").strip()
            if not name:
                ui.notify(f"Enter a {singular.lower()} name first", type="warning")
                return
            adding = True
            add_btn.disable()
            try:
                await api_request("POST", endpoint, json={"name": name})
                add_input.set_value("")
                await items_list.refresh()
                ui.notify(f"{singular} added", type="positive")
            except Exception as exc:
                ui.notify(str(exc), type="negative")
            finally:
                adding = False
                add_btn.enable()

        with ui.row().classes("w-full items-center gap-2"):
            add_input = (
                ui.input(placeholder=f"New {singular.lower()} name...")
                .classes("flex-grow")
                .on("keydown.enter", add_item)
            )
            add_btn = ui.button("Add", icon="add", on_click=add_item)

        await items_list()
