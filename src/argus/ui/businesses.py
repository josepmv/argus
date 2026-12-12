from nicegui import ui

from argus.ui.client import api_request
from argus.ui.layout import render_header

ENDPOINT = "/api/businesses"


def _meta_line(business: dict) -> str:
    parts = [p for p in (business.get("location"), business.get("web"), business.get("coordinates")) if p]
    return " · ".join(parts)


async def render_businesses_page() -> None:
    render_header("businesses")

    with ui.column().classes("w-full max-w-2xl mx-auto p-6 gap-4"):
        ui.label("Businesses").classes("text-2xl font-bold")

        def open_form_dialog(business: dict | None = None) -> None:
            saving = False
            editing = business is not None
            with ui.dialog() as dialog, ui.card().classes("w-96"):
                ui.label("Edit business" if editing else "Add business").classes("text-lg font-semibold")
                name_input = (
                    ui.input("Business name", value=business["business_name"] if editing else "")
                    .props("autofocus")
                    .classes("w-full")
                )
                location_input = ui.input(
                    "Location (optional)", value=(business.get("location") or "") if editing else ""
                ).classes("w-full")
                coordinates_input = ui.input(
                    "Coordinates (optional)", value=(business.get("coordinates") or "") if editing else ""
                ).classes("w-full")
                web_input = ui.input(
                    "Website (optional)", value=(business.get("web") or "") if editing else ""
                ).classes("w-full")
                description_input = ui.textarea(
                    "Description (optional)", value=(business.get("description") or "") if editing else ""
                ).classes("w-full")
                unidentified_checkbox = ui.checkbox(
                    "Unidentified", value=bool(business.get("unidentified")) if editing else False
                )

                async def save() -> None:
                    nonlocal saving
                    if saving:
                        return
                    name = (name_input.value or "").strip()
                    if not name:
                        ui.notify("Business name cannot be empty", type="warning")
                        return
                    payload = {
                        "business_name": name,
                        "location": (location_input.value or "").strip() or None,
                        "coordinates": (coordinates_input.value or "").strip() or None,
                        "web": (web_input.value or "").strip() or None,
                        "description": (description_input.value or "").strip() or None,
                        "unidentified": bool(unidentified_checkbox.value),
                    }
                    saving = True
                    save_btn.disable()
                    try:
                        if editing:
                            await api_request("PATCH", f"{ENDPOINT}/{business['id']}", json=payload)
                        else:
                            await api_request("POST", ENDPOINT, json=payload)
                        dialog.close()
                        await businesses_list.refresh()
                        ui.notify("Business updated" if editing else "Business added", type="positive")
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

        def open_delete_dialog(business: dict) -> None:
            deleting = False
            with ui.dialog() as dialog, ui.card().classes("w-96"):
                ui.label("Delete business").classes("text-lg font-semibold")
                ui.label(f"Delete '{business['business_name']}'?").classes("text-gray-600")

                async def confirm_delete() -> None:
                    nonlocal deleting
                    if deleting:
                        return
                    deleting = True
                    delete_btn.disable()
                    try:
                        await api_request("DELETE", f"{ENDPOINT}/{business['id']}")
                        dialog.close()
                        await businesses_list.refresh()
                        ui.notify("Business deleted", type="positive")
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
        async def businesses_list() -> None:
            try:
                businesses = await api_request("GET", ENDPOINT)
            except Exception as exc:
                ui.label(f"Failed to load businesses: {exc}").classes("text-red-600")
                return

            if not businesses:
                ui.label("No businesses yet. Add one above!").classes("text-gray-400 italic")
                return

            with ui.card().classes("w-full p-0 divide-y"):
                for business in businesses:
                    meta = _meta_line(business)
                    with ui.row().classes("w-full items-center justify-between px-4 py-2.5"):
                        with ui.column().classes("gap-0.5 flex-1 min-w-0"):
                            with ui.row().classes("items-center gap-2"):
                                ui.label(business["business_name"]).classes("text-base font-medium")
                                if business.get("unidentified"):
                                    ui.badge("Unidentified", color="purple").props("outline")
                            if business.get("description"):
                                ui.label(business["description"]).classes("text-sm text-gray-600")
                            if meta:
                                ui.label(meta).classes("text-xs text-gray-500")
                        with ui.row().classes("items-center gap-1"):
                            ui.button(
                                icon="edit", on_click=lambda _e, b=business: open_form_dialog(b)
                            ).props("flat round dense").tooltip("Edit business")
                            ui.button(
                                icon="delete", color="negative", on_click=lambda _e, b=business: open_delete_dialog(b)
                            ).props("flat round dense").tooltip("Delete business")

        ui.button("Add business", icon="add", on_click=lambda: open_form_dialog())

        await businesses_list()


def register_businesses_page() -> None:
    @ui.page("/businesses")
    async def businesses_page() -> None:
        await render_businesses_page()
