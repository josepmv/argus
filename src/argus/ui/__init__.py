from fastapi.responses import RedirectResponse
from nicegui import ui

from argus.ui.accounts import register_accounts_page
from argus.ui.admin import register_admin_page
from argus.ui.businesses import register_businesses_page
from argus.ui.imports import register_import_page
from argus.ui.projects import register_projects_page
from argus.ui.tags import register_tags_page
from argus.ui.transactions import register_transactions_page


def register_ui() -> None:
    @ui.page("/")
    def index() -> RedirectResponse:
        return RedirectResponse(url="/projects", status_code=307)

    register_projects_page()
    register_tags_page()
    register_accounts_page()
    register_businesses_page()
    register_import_page()
    register_transactions_page()
    register_admin_page()
