from datetime import datetime, timezone

from pydantic import BaseModel
from sqlmodel import Field, SQLModel

from argus.config import settings


class Note(SQLModel, table=True):
    id: int | None = Field(default=None, primary_key=True)
    text: str
    created_at: datetime = Field(default_factory=lambda: datetime.now(timezone.utc))


class NoteCreate(BaseModel):
    text: str


class AskRequest(BaseModel):
    prompt: str = settings.default_prompt
    base_url: str | None = None
    model: str | None = None
    api_key: str | None = None


class AskResponse(BaseModel):
    prompt: str
    model: str
    base_url: str
    answer: str
