import httpx
from nicegui import ui

from argus.config import settings


async def _api(method: str, path: str, *, timeout: float = 10.0, **kwargs):
    base_url = settings.api_base_url.rstrip("/")
    async with httpx.AsyncClient(base_url=base_url, timeout=httpx.Timeout(timeout, connect=10.0)) as client:
        resp = await client.request(method, path, **kwargs)
    if not resp.is_success:
        detail = resp.json().get("detail", resp.text) if resp.headers.get("content-type", "").startswith("application/json") else resp.text
        raise RuntimeError(f"HTTP {resp.status_code}: {detail}")
    return resp.json()


async def _notes_card() -> None:
    with ui.card().classes("w-full"):
        with ui.row().classes("w-full items-center justify-between"):
            ui.label("1. Notes (FastAPI + SQLModel / SQLite)").classes("text-lg font-semibold")
            try:
                await _api("GET", "/api/health")
                ui.badge("API: ok", color="positive")
            except Exception as exc:
                ui.badge(f"API error: {exc}", color="negative")

        @ui.refreshable
        async def notes_list() -> None:
            try:
                notes = await _api("GET", "/api/notes")
            except Exception as exc:
                ui.label(f"Failed to load notes: {exc}").classes("text-red-600")
                return
            if not notes:
                ui.label("No notes yet. Add one above!").classes("text-gray-400 italic")
            for note in notes:
                ui.label(f"#{note['id']}: {note['text']}")

        async def add_note() -> None:
            text = (note_input.value or "").strip()
            if not text:
                ui.notify("Enter some text first", type="warning")
                return
            try:
                await _api("POST", "/api/notes", json={"text": text})
                note_input.set_value("")
                notes_list.refresh()
            except Exception as exc:
                ui.notify(str(exc), type="negative")

        with ui.row().classes("w-full items-center gap-2"):
            note_input = ui.input(placeholder="Write a quick note...").classes("flex-grow").on("keydown.enter", add_note)
            ui.button("Add Note", on_click=add_note)

        await notes_list()


def _ask_ai_card() -> None:
    with ui.card().classes("w-full"):
        ui.label("2. Ask AI (PydanticAI + OpenAI-compatible URL)").classes("text-lg font-semibold")

        base_url = ui.input("OpenAI-compatible Base URL", value=settings.openai_base_url).classes("w-full")
        with ui.row().classes("w-full gap-2"):
            model = ui.input("Model", value=settings.openai_model).classes("flex-1")
            api_key = ui.input("API Key (blank = env)", password=True, password_toggle_button=True).classes("flex-1")
        prompt = ui.textarea("Prompt", value=settings.default_prompt).classes("w-full")

        async def run_ask() -> None:
            spinner.visible = True
            ask_btn.disable()
            answer.visible = True
            answer.set_content("_Thinking..._")
            try:
                data = await _api(
                    "POST",
                    "/api/ask",
                    timeout=settings.llm_timeout_seconds,
                    json={
                        "prompt": prompt.value,
                        "base_url": base_url.value or None,
                        "model": model.value or None,
                        "api_key": api_key.value or None,
                    },
                )
                answer.set_content(data["answer"])
            except Exception as exc:
                answer.set_content(f"**Request failed ({type(exc).__name__}):** {exc or repr(exc)}")
            finally:
                spinner.visible = False
                ask_btn.enable()

        with ui.row().classes("items-center gap-3"):
            ask_btn = ui.button("Ask about Argus", icon="auto_awesome", on_click=run_ask)
            spinner = ui.spinner(size="sm")
            spinner.visible = False

        answer = ui.markdown("").classes("w-full mt-2 p-3 bg-gray-50 rounded")
        answer.visible = False


def register_ui() -> None:
    @ui.page("/")
    async def index() -> None:
        with ui.column().classes("w-full max-w-2xl mx-auto p-6 gap-6"):
            ui.label("Argus — Hello World").classes("text-3xl font-bold")
            ui.label("uv + FastAPI + SQLModel (SQLite) + NiceGUI + PydanticAI").classes("text-gray-500")
            await _notes_card()
            _ask_ai_card()
