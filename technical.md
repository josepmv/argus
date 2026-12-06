Technical architecture

We will use:
- `uv` as package management.
- The python stack of `pydantic` + `fastAPI` + `SQLModel`.
- As frontend `NiceGUI`.
- As database: `SQLite` we want to keep things easy. We don't need a PostgreSQL.

First decision to take:
- Do we use fastAPI from the beginning or we modularize the app good enough that we start without but we could move to fastAPI easily?