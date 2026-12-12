from nicegui import ui

from argus.ui.master_table import render_master_table_page


def register_tags_page() -> None:
    @ui.page("/tags")
    async def tags_page() -> None:
        await render_master_table_page(
            active="tags",
            title="Tags",
            singular="Tag",
            endpoint="/api/tags",
        )
