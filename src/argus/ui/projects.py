from nicegui import ui

from argus.ui.master_table import render_master_table_page


def register_projects_page() -> None:
    @ui.page("/projects")
    async def projects_page() -> None:
        await render_master_table_page(
            active="projects",
            title="Projects",
            singular="Project",
            endpoint="/api/projects",
        )
