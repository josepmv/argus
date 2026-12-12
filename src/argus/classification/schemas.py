import json
from datetime import datetime
from decimal import Decimal

from pydantic import BaseModel, Field, field_validator, model_validator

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

    @field_validator("business_name", "description")
    @classmethod
    def _validate_non_empty(cls, value: str) -> str:
        stripped = value.strip()
        if not stripped:
            raise ValueError("field cannot be empty")
        return stripped

    @field_validator("location", "coordinates", "web")
    @classmethod
    def _normalize_optional(cls, value: str | None) -> str | None:
        return _strip_optional(value)


class BusinessIdentificationResult(BaseModel):
    identified: bool
    business: IdentifiedBusiness | None = None

    @field_validator("business", mode="before")
    @classmethod
    def _parse_json_string_business(cls, value: object) -> object:
        # Small models sometimes send the nested object as a JSON-encoded string.
        if isinstance(value, str):
            stripped = value.strip()
            if not stripped or stripped == "null":
                return None
            try:
                return json.loads(stripped)
            except json.JSONDecodeError:
                return value  # let normal validation report the type error
        return value

    @model_validator(mode="after")
    def _validate_consistency(self) -> "BusinessIdentificationResult":
        if self.identified and self.business is None:
            raise ValueError("business must be provided when identified is True")
        if not self.identified and self.business is not None:
            raise ValueError("business must be None when identified is False")
        return self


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
