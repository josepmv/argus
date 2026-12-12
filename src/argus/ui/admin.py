from nicegui import ui

from argus.ui.client import api_request
from argus.ui.layout import render_header

OUTCOME_COLUMNS = [
    {"name": "merchant_name", "label": "Merchant", "field": "merchant_name", "align": "left"},
    {"name": "outcome", "label": "Outcome", "field": "outcome", "align": "left"},
    {"name": "business_name", "label": "Business", "field": "business_name", "align": "left"},
    {"name": "transactions_updated", "label": "Transactions", "field": "transactions_updated", "align": "right"},
]

_OUTCOME_LABELS = {
    "cache_hit": "Cache hit",
    "identified": "Identified",
    "unidentified": "Unidentified",
    "error": "Error",
}


def _stat_card(title: str, value_classes: str = "text-slate-900") -> ui.label:
    with ui.card().classes("flex-1 min-w-[140px] p-4 shadow-none border border-slate-200"):
        ui.label(title).classes("text-xs font-semibold uppercase tracking-wide text-slate-500")
        return ui.label("0").classes(f"text-2xl font-bold mt-1 {value_classes}")


async def render_admin_page() -> None:
    render_header("admin")

    with ui.column().classes("w-full max-w-4xl mx-auto p-6 gap-4"):
        ui.label("Admin — Business Identification").classes("text-2xl font-bold")

        try:
            initial = await api_request("GET", "/api/admin/business-identification/status")
        except Exception as exc:
            ui.label(f"Failed to load admin status: {exc}").classes("text-red-600")
            return

        with ui.row().classes("w-full gap-3 flex-wrap"):
            pending_lbl = _stat_card("Pending")
            identified_lbl = _stat_card("Identified", "text-emerald-700")
            unidentified_lbl = _stat_card("Unidentified", "text-purple-700")
            known_lbl = _stat_card("Known Businesses", "text-sky-700")

        with ui.row().classes("items-center gap-3"):
            run_btn = ui.button("Run Business Identification", color="primary")
            stop_btn = ui.button("Stop", color="negative")
            state_lbl = ui.label("").classes("text-sm text-slate-600")

        progress_bar = ui.linear_progress(value=0.0, show_value=False).classes("w-full")
        counters_lbl = ui.label("").classes("text-sm text-slate-600")
        error_lbl = ui.label("").classes("text-sm text-red-600")
        error_lbl.set_visibility(False)

        outcomes_table = ui.table(
            columns=OUTCOME_COLUMNS,
            rows=[],
            row_key="merchant_name",
            pagination=25,
        ).classes("w-full")

        poll_timer: ui.timer | None = None

        def apply_status(data: dict) -> None:
            state = data.get("state", "idle")
            summary = data.get("summary", {})
            progress = data.get("progress", {})
            is_running = state == "running"

            pending_lbl.set_text(str(summary.get("pending_transactions", 0)))
            identified_lbl.set_text(str(summary.get("identified_transactions", 0)))
            unidentified_lbl.set_text(str(summary.get("unidentified_transactions", 0)))
            known_lbl.set_text(str(summary.get("known_businesses", 0)))

            run_btn.set_enabled(not is_running)
            stop_btn.set_enabled(is_running)

            total_m = progress.get("total_merchants", 0)
            done_m = progress.get("processed_merchants", 0)
            current = progress.get("current_merchant")
            ratio = (done_m / total_m) if total_m > 0 else (1.0 if state == "completed" else 0.0)
            progress_bar.set_value(ratio)

            if is_running:
                suffix = f' — current: "{current}"' if current else ""
                state_lbl.set_text(f"Running ({done_m} / {total_m} merchants){suffix}")
            else:
                state_lbl.set_text(f"Status: {state.capitalize()} ({done_m} / {total_m} merchants)")

            counters_lbl.set_text(
                f"Cache hits: {progress.get('cache_hits', 0)} · "
                f"Newly identified: {progress.get('newly_identified', 0)} · "
                f"Unidentified: {progress.get('unidentified', 0)} · "
                f"Errors: {progress.get('errors', 0)}"
            )

            err = data.get("error")
            error_lbl.set_text(f"Job error: {err}" if err else "")
            error_lbl.set_visibility(bool(err))

            rows = [
                {
                    "merchant_name": item["merchant_name"],
                    "outcome": _OUTCOME_LABELS.get(item["outcome"], item["outcome"]),
                    "business_name": item.get("business_name") or (item.get("error") or "—"),
                    "transactions_updated": item.get("transactions_updated", 0),
                }
                for item in reversed(progress.get("outcomes", []))
            ]
            outcomes_table.rows = rows
            outcomes_table.update()

            if poll_timer is not None:
                poll_timer.active = is_running

        async def poll_status() -> None:
            try:
                data = await api_request("GET", "/api/admin/business-identification/status")
                apply_status(data)
            except Exception as exc:
                ui.notify(f"Status refresh failed: {exc}", type="negative")

        async def start_job() -> None:
            try:
                data = await api_request("POST", "/api/admin/business-identification/start")
                apply_status(data)
            except Exception as exc:
                ui.notify(f"Could not start job: {exc}", type="negative")

        async def stop_job() -> None:
            try:
                data = await api_request("POST", "/api/admin/business-identification/cancel")
                apply_status(data)
            except Exception as exc:
                ui.notify(f"Could not stop job: {exc}", type="negative")

        run_btn.on_click(start_job)
        stop_btn.on_click(stop_job)
        poll_timer = ui.timer(1.0, poll_status, active=False)
        apply_status(initial)


def register_admin_page() -> None:
    @ui.page("/admin")
    async def admin_page() -> None:
        await render_admin_page()
