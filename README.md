# Argus
Audit expenses from credit cards and accounts

## Why Argus

In Greek mythology, Argus Panoptes was a giant with a hundred eyes.

He was known as the all-seeing guardian. Even when some of his eyes were sleeping, others remained awake.

His defining characteristic was simple: **Nothing escaped his attention.**

This is an incredibly interesting metaphor for a financial auditing platform.
Think about what your website does:
- Connects multiple bank accounts and credit cards.
- Sees every transaction.
- Identifies recurring subscriptions.
- Detects unusual spending.
- Finds forgotten payments.
- Recognises patterns that humans often overlook.
- Reveals where money is actually going.

**ARGUS becomes the entity watching over your financial world.**


## Quick start

```bash
uv sync
uv run uvicorn argus.main:app --reload
```

Open `http://localhost:8000` (UI) or `http://localhost:8000/docs` (FastAPI docs).

Copy `.env.example` to `.env` to override defaults (`OPENAI_BASE_URL`, `OPENAI_MODEL`, `OPENAI_API_KEY`, etc.).

Run tests:

```bash
uv run pytest
```

### Windows: use `python -m`

On Windows with Smart App Control (or another application control policy) turned on, the commands above fail with:

```
error: Failed to spawn: uvicorn
  cause: An Application Control policy has blocked this file. (os error 4551)
```

Windows blocks the unsigned `uvicorn.exe` / `pytest.exe` launchers that `uv` creates in `.venv\Scripts`. Run the same tools through Python instead:

```powershell
uv run python -m uvicorn argus.main:app --reload
uv run python -m pytest
```

This is only needed on Windows; on macOS and Linux the commands above work as they are.
