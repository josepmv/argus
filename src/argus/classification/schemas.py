from datetime import datetime
from decimal import Decimal

from pydantic import BaseModel, Field, field_validator

from argus.models import ProjectRead, TagRead


def _strip_optional(value: str | None) -> str | None:
    if value is None:
        return None
    stripped = value.strip()
    return stripped or None


class TransactionInput(BaseModel):
    date_time: datetime
    merchant_name: str
    amount: Decimal
    currency: str | None = None
    location: str | None = None
    coordinates: str | None = None

    @field_validator("merchant_name")
    @classmethod
    def _validate_merchant_name(cls, value: str) -> str:
        stripped = value.strip()
        if not stripped:
            raise ValueError("merchant_name cannot be empty")
        return stripped

    @field_validator("currency", "location", "coordinates")
    @classmethod
    def _normalize_optional(cls, value: str | None) -> str | None:
        return _strip_optional(value)


class IdentifiedBusiness(BaseModel):
    business_name: str
    location: str | None = None
    coordinates: str | None = None
    web: str | None = None
    description: str

    @field_validator("location", "coordinates", "web")
    @classmethod
    def _normalize_optional(cls, value: str | None) -> str | None:
        return _strip_optional(value)


class BusinessIdentificationResult(BaseModel):
    identified: bool
    business: IdentifiedBusiness | None = None


class ClassificationResult(BaseModel):
    project: ProjectRead | None = None
    tags: list[TagRead] = Field(default_factory=list)
    reasoning: str | None = None


class IdentifyBusinessRequest(BaseModel):
    merchant_name: str
    location: str | None = None
    coordinates: str | None = None
    max_search_queries: int | None = None
    base_url: str | None = None
    model: str | None = None
    api_key: str | None = None

    @field_validator("merchant_name")
    @classmethod
    def _validate_merchant_name(cls, value: str) -> str:
        stripped = value.strip()
        if not stripped:
            raise ValueError("merchant_name cannot be empty")
        return stripped

    @field_validator("location", "coordinates")
    @classmethod
    def _normalize_optional(cls, value: str | None) -> str | None:
        return _strip_optional(value)


class ClassifyRequest(BaseModel):
    transaction: TransactionInput
    business: IdentifiedBusiness | None = None
    projects: list[ProjectRead] | None = None
    tags: list[TagRead] | None = None
    base_url: str | None = None
    model: str | None = None
    api_key: str | None = None
