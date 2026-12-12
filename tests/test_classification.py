import asyncio
from datetime import datetime
from decimal import Decimal

import pytest
from pydantic import ValidationError
from pydantic_ai.messages import ModelMessage, ModelResponse, ToolCallPart, ToolReturnPart
from pydantic_ai.models.function import AgentInfo, FunctionModel

from argus.classification.business_identifier import identify_business
from argus.classification.classifier import classify_transaction
from argus.classification.schemas import (
    BusinessIdentificationResult,
    ClassificationResult,
    IdentifiedBusiness,
    TransactionInput,
)
from argus.classification.search import DuckDuckGoSearchProvider, SearchResult
from argus.models import ProjectRead, TagRead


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


class FakeSearchProvider:
    def __init__(self, responses: dict[str, list[SearchResult]] | None = None, error: Exception | None = None):
        self.queries: list[str] = []
        self._responses = responses or {}
        self._error = error

    async def search(self, query: str, max_results: int = 5) -> list[SearchResult]:
        self.queries.append(query)
        if self._error is not None:
            raise self._error
        return self._responses.get(
            query,
            [SearchResult(title="Result", url="https://example.com", snippet=f"Info for {query}")],
        )


def _tool_returns(messages: list[ModelMessage]) -> list[str]:
    returns: list[str] = []
    for msg in messages:
        for part in getattr(msg, "parts", []):
            if isinstance(part, ToolReturnPart):
                returns.append(str(part.content))
    return returns


def test_identify_business_multi_query_success() -> None:
    provider = FakeSearchProvider(
        {
            "SQ LA MAR 042": [
                SearchResult(title="La Mar BCN", url="https://lamar.example.com", snippet="Seafood restaurant in Barcelona")
            ],
            "La Mar Barcelona address website": [
                SearchResult(
                    title="La Mar - Contact",
                    url="https://lamar.example.com/contact",
                    snippet="Carrer del Mar 12, Barcelona (41.3851, 2.1734)",
                )
            ],
        }
    )

    def fake_llm(messages: list[ModelMessage], info: AgentInfo) -> ModelResponse:
        returns = _tool_returns(messages)
        if len(returns) == 0:
            return ModelResponse(parts=[ToolCallPart("web_search", {"query": "SQ LA MAR 042"})])
        if len(returns) == 1:
            return ModelResponse(parts=[ToolCallPart("web_search", {"query": "La Mar Barcelona address website"})])
        return ModelResponse(
            parts=[
                ToolCallPart(
                    "final_result",
                    {
                        "identified": True,
                        "business": {
                            "business_name": "La Mar",
                            "location": "Carrer del Mar 12, Barcelona, Spain",
                            "coordinates": "41.3851, 2.1734",
                            "web": "https://lamar.example.com",
                            "description": "La Mar is a Mediterranean seafood restaurant located in Barcelona.",
                        },
                    },
                )
            ]
        )

    result = asyncio.run(
        identify_business(
            "SQ *LA MAR 042",
            location="Barcelona",
            search_provider=provider,
            model=FunctionModel(fake_llm),
        )
    )
    assert provider.queries == ["SQ LA MAR 042", "La Mar Barcelona address website"]
    assert result.identified is True
    assert result.business is not None
    assert result.business.business_name == "La Mar"
    assert result.business.location == "Carrer del Mar 12, Barcelona, Spain"
    assert result.business.coordinates == "41.3851, 2.1734"
    assert result.business.web == "https://lamar.example.com"
    assert "seafood restaurant" in result.business.description


def test_identify_business_unidentified() -> None:
    provider = FakeSearchProvider()

    def fake_llm(messages: list[ModelMessage], info: AgentInfo) -> ModelResponse:
        return ModelResponse(
            parts=[ToolCallPart("final_result", {"identified": False, "business": None})]
        )

    result = asyncio.run(
        identify_business(
            "UNKNOWN 99999",
            search_provider=provider,
            model=FunctionModel(fake_llm),
        )
    )
    assert result == BusinessIdentificationResult(identified=False, business=None)


def test_identify_business_enforces_search_budget() -> None:
    provider = FakeSearchProvider()
    observed_third_return: list[str] = []

    def fake_llm(messages: list[ModelMessage], info: AgentInfo) -> ModelResponse:
        returns = _tool_returns(messages)
        if len(returns) == 0:
            return ModelResponse(parts=[ToolCallPart("web_search", {"query": "q1"})])
        if len(returns) == 1:
            return ModelResponse(parts=[ToolCallPart("web_search", {"query": "q2"})])
        if len(returns) == 2:
            return ModelResponse(parts=[ToolCallPart("web_search", {"query": "q3"})])
        observed_third_return.append(returns[2])
        return ModelResponse(
            parts=[ToolCallPart("final_result", {"identified": False, "business": None})]
        )

    result = asyncio.run(
        identify_business(
            "CRYPTIC MERCHANT",
            search_provider=provider,
            max_search_queries=2,
            model=FunctionModel(fake_llm),
        )
    )
    assert provider.queries == ["q1", "q2"]
    assert len(observed_third_return) == 1
    assert "search limit" in observed_third_return[0].lower()
    assert result.identified is False


def test_identify_business_handles_search_provider_error() -> None:
    provider = FakeSearchProvider(error=RuntimeError("network down"))
    observed_error: list[str] = []

    def fake_llm(messages: list[ModelMessage], info: AgentInfo) -> ModelResponse:
        returns = _tool_returns(messages)
        if len(returns) == 0:
            return ModelResponse(parts=[ToolCallPart("web_search", {"query": "La Mar"})])
        observed_error.append(returns[0])
        return ModelResponse(
            parts=[ToolCallPart("final_result", {"identified": False, "business": None})]
        )

    result = asyncio.run(
        identify_business(
            "La Mar",
            search_provider=provider,
            model=FunctionModel(fake_llm),
        )
    )
    assert len(observed_error) == 1
    assert "network down" in observed_error[0]
    assert result.identified is False


def _prompt_text(messages: list[ModelMessage]) -> str:
    chunks: list[str] = []
    for msg in messages:
        for part in getattr(msg, "parts", []):
            content = getattr(part, "content", None)
            if isinstance(content, str):
                chunks.append(content)
    return "\n".join(chunks)


def test_classify_transaction_with_identified_business() -> None:
    captured_prompts: list[str] = []

    def fake_llm(messages: list[ModelMessage], info: AgentInfo) -> ModelResponse:
        captured_prompts.append(_prompt_text(messages))
        return ModelResponse(
            parts=[
                ToolCallPart(
                    "final_result",
                    {
                        "project_id": 10,
                        "tag_ids": [1],
                        "reasoning": "Date is in July 2026 and amount is under 10 EUR.",
                    },
                )
            ]
        )

    tx = TransactionInput(
        date_time=datetime(2026, 7, 15, 9, 15),
        merchant_name="SQ *LA MAR 042",
        amount=Decimal("6.50"),
        currency="EUR",
        location="Barcelona",
    )
    biz = IdentifiedBusiness(
        business_name="La Mar Cafe",
        location="Carrer del Mar 12, Barcelona",
        coordinates="41.3851, 2.1734",
        web="https://lamar.example.com",
        description="Seaside cafe and restaurant in Barcelona.",
    )
    projects = [
        ProjectRead(
            id=10,
            name="Holiday Trip July 2026",
            description="Summer trip to Spain",
            assign_rules="Assign expenses dated in July 2026.",
        )
    ]
    tags = [
        TagRead(
            id=1,
            name="coffee",
            description="Quick coffee or snack",
            assign_rules="If amount is less than 10 EUR at a cafe/restaurant, assign coffee.",
        ),
        TagRead(
            id=2,
            name="restaurant",
            description="Full sit-down meal",
            assign_rules="If amount is 10 EUR or more at a cafe/restaurant, assign restaurant.",
        ),
    ]

    result = asyncio.run(
        classify_transaction(
            tx,
            projects,
            tags,
            business=biz,
            model=FunctionModel(fake_llm),
        )
    )

    assert len(captured_prompts) == 1
    prompt = captured_prompts[0]
    assert "2026-07-15" in prompt
    assert "6.50" in prompt
    assert "EUR" in prompt
    assert "SQ *LA MAR 042" in prompt
    assert "La Mar Cafe" in prompt
    assert "41.3851, 2.1734" in prompt
    assert "https://lamar.example.com" in prompt
    assert "Seaside cafe and restaurant" in prompt
    assert "Assign expenses dated in July 2026." in prompt
    assert "If amount is less than 10 EUR" in prompt

    assert result.project == projects[0]
    assert result.tags == [tags[0]]
    assert result.reasoning is not None


def test_classify_transaction_merchant_name_only() -> None:
    captured_prompts: list[str] = []

    def fake_llm(messages: list[ModelMessage], info: AgentInfo) -> ModelResponse:
        captured_prompts.append(_prompt_text(messages))
        return ModelResponse(
            parts=[
                ToolCallPart(
                    "final_result",
                    {
                        "project_id": None,
                        "tag_ids": [2],
                        "reasoning": "Matched merchant name and amount >= 10 EUR.",
                    },
                )
            ]
        )

    tx = TransactionInput(
        date_time=datetime(2026, 8, 2, 21, 0),
        merchant_name="RESTAURANTE EL FARO",
        amount=Decimal("48.00"),
        currency="EUR",
    )
    tags = [TagRead(id=2, name="restaurant", description="Dining out")]

    result = asyncio.run(
        classify_transaction(
            tx,
            [],
            tags,
            business=None,
            model=FunctionModel(fake_llm),
        )
    )

    prompt = captured_prompts[0]
    assert "RESTAURANTE EL FARO" in prompt
    assert "48.00" in prompt
    assert "2026-08-02" in prompt
    assert "Identified Business:" not in prompt
    assert result.project is None
    assert result.tags == [tags[0]]


def test_classify_transaction_filters_hallucinated_and_duplicate_ids() -> None:
    def fake_llm(messages: list[ModelMessage], info: AgentInfo) -> ModelResponse:
        return ModelResponse(
            parts=[
                ToolCallPart(
                    "final_result",
                    {
                        "project_id": 999,
                        "tag_ids": [1, 999, 1, 2],
                        "reasoning": "Picked some IDs.",
                    },
                )
            ]
        )

    tx = TransactionInput(
        date_time=datetime(2026, 7, 15, 13, 0),
        merchant_name="LA MAR",
        amount=Decimal("25.00"),
    )
    projects = [ProjectRead(id=10, name="Trip")]
    tags = [TagRead(id=1, name="restaurant"), TagRead(id=2, name="travel")]

    result = asyncio.run(
        classify_transaction(tx, projects, tags, model=FunctionModel(fake_llm))
    )
    assert result.project is None
    assert [t.id for t in result.tags] == [1, 2]


def test_classify_transaction_empty_projects_and_tags_skips_llm() -> None:
    def fail_if_called(messages: list[ModelMessage], info: AgentInfo) -> ModelResponse:
        raise AssertionError("LLM should not be called")

    tx = TransactionInput(
        date_time=datetime(2026, 7, 15, 13, 0),
        merchant_name="LA MAR",
        amount=Decimal("25.00"),
    )
    result = asyncio.run(
        classify_transaction(tx, [], [], model=FunctionModel(fail_if_called))
    )
    assert result == ClassificationResult(project=None, tags=[], reasoning=None)
