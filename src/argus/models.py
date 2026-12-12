from pydantic import BaseModel, ConfigDict
from sqlalchemy import Column, String
from sqlmodel import Field, SQLModel

from argus.config import settings


class Project(SQLModel, table=True):
    id: int | None = Field(default=None, primary_key=True)
    name: str = Field(
        sa_column=Column(String(collation="NOCASE"), unique=True, index=True, nullable=False),
    )
    description: str | None = Field(default=None)
    assign_rules: str | None = Field(default=None)


class ProjectCreate(BaseModel):
    name: str
    description: str | None = None
    assign_rules: str | None = None


class ProjectUpdate(BaseModel):
    name: str | None = None
    description: str | None = None
    assign_rules: str | None = None


class ProjectRead(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    name: str
    description: str | None = None
    assign_rules: str | None = None


class Tag(SQLModel, table=True):
    id: int | None = Field(default=None, primary_key=True)
    name: str = Field(
        sa_column=Column(String(collation="NOCASE"), unique=True, index=True, nullable=False),
    )
    description: str | None = Field(default=None)
    assign_rules: str | None = Field(default=None)


class TagCreate(BaseModel):
    name: str
    description: str | None = None
    assign_rules: str | None = None


class TagUpdate(BaseModel):
    name: str | None = None
    description: str | None = None
    assign_rules: str | None = None


class TagRead(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    name: str
    description: str | None = None
    assign_rules: str | None = None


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
