from nicegui import ui

NAV_ITEMS = (
    ("projects", "Projects", "/projects"),
    ("tags", "Tags", "/tags"),
    ("accounts", "Accounts", "/accounts"),
    ("businesses", "Businesses", "/businesses"),
    ("import", "Import", "/import"),
    ("transactions", "Transactions", "/transactions"),
    ("admin", "Admin", "/admin"),
)


def render_header(active: str) -> None:
    with ui.header().classes("items-center justify-between px-6 bg-slate-900 text-white"):
        ui.link("Argus", "/projects").classes("text-xl font-bold text-white no-underline")
        with ui.row().classes("items-center gap-2"):
            for key, label, target in NAV_ITEMS:
                active_cls = "bg-white/20 font-semibold" if active == key else "hover:bg-white/10"
                ui.link(label, target).classes(f"px-3 py-1.5 rounded text-white no-underline {active_cls}")
