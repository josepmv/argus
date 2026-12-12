from fastapi.responses import RedirectResponse
from nicegui import ui

from argus.ui.projects import register_projects_page
from argus.ui.tags import register_tags_page


def register_ui() -> None:
    @ui.page("/")
    def index() -> RedirectResponse:
        return RedirectResponse(url="/projects", status_code=307)

    register_projects_page()
    register_tags_page()
