import re
from decimal import Decimal
from enum import Enum

from pydantic import BaseModel, ConfigDict, NaiveDatetime, field_validator
from sqlalchemy import Column, String, UniqueConstraint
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


class AccountKind(str, Enum):
    CREDIT_CARD = "credit_card"
    BANK_ACCOUNT = "bank_account"


class Account(SQLModel, table=True):
    __tablename__ = "accounts"

    id: int | None = Field(default=None, primary_key=True)
    name: str = Field(
        sa_column=Column(String(collation="NOCASE"), unique=True, index=True, nullable=False),
    )
    bank: str
    kind: str
    currency: str = "EUR"


_CURRENCY_RE = re.compile(r"^[A-Za-z]{3}$")


class AccountCreate(BaseModel):
    name: str
    bank: str
    kind: AccountKind
    currency: str = "EUR"

    @field_validator("currency")
    @classmethod
    def _currency_code(cls, value: str) -> str:
        value = value.strip()
        if not _CURRENCY_RE.match(value):
            raise ValueError("currency must be a 3-letter code")
        return value.upper()


class AccountUpdate(AccountCreate):
    pass


class AccountRead(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    name: str
    bank: str
    kind: str
    currency: str


UNKNOWN_BUSINESS_ID = 0
UNKNOWN_BUSINESS_NAME = "Unidentified"
UNKNOWN_BUSINESS_DESCRIPTION = "Business could not be identified"


class Business(SQLModel, table=True):
    __tablename__ = "businesses"

    id: int | None = Field(default=None, primary_key=True)
    business_name: str = Field(
        sa_column=Column(String(collation="NOCASE"), unique=True, index=True, nullable=False),
    )
    location: str | None = Field(default=None)
    coordinates: str | None = Field(default=None)
    web: str | None = Field(default=None)
    description: str | None = Field(default=None)


class BusinessCreate(BaseModel):
    business_name: str
    location: str | None = None
    coordinates: str | None = None
    web: str | None = None
    description: str | None = None


class BusinessUpdate(BaseModel):
    business_name: str | None = None
    location: str | None = None
    coordinates: str | None = None
    web: str | None = None
    description: str | None = None


class BusinessRead(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    business_name: str
    location: str | None = None
    coordinates: str | None = None
    web: str | None = None
    description: str | None = None


class BusinessLookup(SQLModel, table=True):
    __tablename__ = "business_lookups"

    id: int | None = Field(default=None, primary_key=True)
    merchant_name: str = Field(
        sa_column=Column(String(collation="NOCASE"), unique=True, index=True, nullable=False),
    )
    business_id: int = Field(foreign_key="businesses.id", index=True)


class Transaction(SQLModel, table=True):
    """A card or account movement. Parsers return unsaved instances (no id, no account_id)."""

    __tablename__ = "transactions"
    __table_args__ = (
        UniqueConstraint("account_id", "purchased_at", "amount", name="uq_transaction_account_time_amount"),
    )

    id: int | None = Field(default=None, primary_key=True)
    account_id: int | None = Field(default=None, foreign_key="accounts.id", index=True)
    business_id: int | None = Field(default=None, foreign_key="businesses.id", index=True)
    purchased_at: NaiveDatetime
    settled_at: NaiveDatetime | None = None
    description: str
    amount: Decimal = Field(max_digits=12, decimal_places=2)
    fee: Decimal = Field(default=Decimal("0"), max_digits=12, decimal_places=2)


class ImportResult(BaseModel):
    """Outcome of a preview or an import. Shown once in the UI, never stored."""

    imported: int
    duplicates: int
    skipped: int
    new_rows: list[Transaction]
    duplicate_rows: list[Transaction]


class ImporterInfo(BaseModel):
    name: str
    label: str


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
