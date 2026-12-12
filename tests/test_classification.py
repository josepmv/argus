import asyncio
from datetime import datetime
from decimal import Decimal

import pytest
from pydantic import ValidationError

from argus.classification.schemas import (
    BusinessIdentificationResult,
    IdentifiedBusiness,
    TransactionInput,
)
from argus.classification.search import DuckDuckGoSearchProvider, SearchResult


def test_transaction_input_rejects_blank_merchant() -> None:
    with pytest.raises(ValidationError):
        TransactionInput(
            date_time=datetime(2026, 7, 15, 13, 30),
            merchant_name="   ",
            amount=Decimal("42.50"),
        )


def test_transaction_input_normalizes_optional_fields() -> None:
    tx = TransactionInput(
        date_time=datetime(2026, 7, 15, 13, 30),
        merchant_name="  La Mar  ",
        amount=Decimal("8.50"),
        currency="  EUR  ",
        location="   ",
        coordinates="  41.3851, 2.1734  ",
    )
    assert tx.merchant_name == "La Mar"
    assert tx.currency == "EUR"
    assert tx.location is None
    assert tx.coordinates == "41.3851, 2.1734"


def test_identified_business_includes_coordinates() -> None:
    biz = IdentifiedBusiness(
        business_name="La Mar",
        location="Barcelona, Spain",
        coordinates="41.3851, 2.1734",
        web="https://lamar.example.com",
        description="Mediterranean seafood restaurant in Barcelona.",
    )
    res = BusinessIdentificationResult(identified=True, business=biz)
    assert res.business is not None
    assert res.business.coordinates == "41.3851, 2.1734"


def test_duckduckgo_provider_normalizes_results(monkeypatch) -> None:
    class FakeDDGS:
        def text(self, query: str, max_results: int = 5):
            return [
                {"title": "La Mar", "href": "https://lamar.example.com", "body": "Seafood restaurant"},
                {"title": "", "href": "", "body": ""},
            ]

    monkeypatch.setattr("argus.classification.search.DDGS", FakeDDGS)
    provider = DuckDuckGoSearchProvider()
    results = asyncio.run(provider.search("La Mar Barcelona", max_results=3))
    assert results == [
        SearchResult(title="La Mar", url="https://lamar.example.com", snippet="Seafood restaurant")
    ]
