from collections.abc import Callable, Generator
from pathlib import Path

from sqlalchemy import text
from sqlmodel import Session, SQLModel, create_engine

from argus.config import settings
from argus.models import (
    UNKNOWN_BUSINESS_DESCRIPTION,
    UNKNOWN_BUSINESS_ID,
    UNKNOWN_BUSINESS_NAME,
    Business,
)


def _prepare_sqlite_path(database_url: str) -> None:
    if database_url.startswith("sqlite:///") and not database_url.startswith("sqlite:///:memory:"):
        db_path = Path(database_url.removeprefix("sqlite:///"))
        db_path.parent.mkdir(parents=True, exist_ok=True)


def create_db_engine(database_url: str | None = None):
    url = database_url or settings.database_url
    _prepare_sqlite_path(url)
    connect_args = {"check_same_thread": False} if url.startswith("sqlite") else {}
    return create_engine(url, connect_args=connect_args)


engine = create_db_engine()


_MIGRATION_COLUMNS: dict[str, tuple[tuple[str, str], ...]] = {
    "project": (("description", "VARCHAR"), ("assign_rules", "VARCHAR")),
    "tag": (("description", "VARCHAR"), ("assign_rules", "VARCHAR")),
    "transactions": (("business_id", "INTEGER REFERENCES businesses(id)"),),
}


def _ensure_sqlite_columns(target_engine) -> None:
    if target_engine.dialect.name != "sqlite":
        return
    with target_engine.begin() as conn:
        for table_name, columns in _MIGRATION_COLUMNS.items():
            existing = {
                row[1]
                for row in conn.execute(text(f"PRAGMA table_info({table_name})")).fetchall()
            }
            if not existing:
                continue
            for col, col_type in columns:
                if col not in existing:
                    conn.execute(text(f"ALTER TABLE {table_name} ADD COLUMN {col} {col_type}"))


def _seed_unknown_business(target_engine) -> None:
    with Session(target_engine) as session:
        if session.get(Business, UNKNOWN_BUSINESS_ID) is None:
            session.add(
                Business(
                    id=UNKNOWN_BUSINESS_ID,
                    business_name=UNKNOWN_BUSINESS_NAME,
                    description=UNKNOWN_BUSINESS_DESCRIPTION,
                )
            )
            session.commit()


def init_db(db_engine=None) -> None:
    target_engine = db_engine or engine
    SQLModel.metadata.create_all(target_engine)
    _ensure_sqlite_columns(target_engine)
    _seed_unknown_business(target_engine)


def get_session() -> Generator[Session, None, None]:
    with Session(engine) as session:
        yield session


def get_session_factory() -> Callable[[], Session]:
    return lambda: Session(engine)
