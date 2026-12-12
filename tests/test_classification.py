import asyncio
from datetime import datetime
from decimal import Decimal

import pytest
from fastapi.testclient import TestClient
from pydantic import ValidationError
from pydantic_ai.messages import ModelMessage, ModelResponse, ToolCallPart, ToolReturnPart
from pydantic_ai.models.function import AgentInfo, FunctionModel
from sqlmodel import Session, SQLModel, create_engine
from sqlmodel.pool import StaticPool

import argus.api as api_module
import argus.classification.classifier as classifier_module
import argus.main as main_module
from argus.classification.business_identifier import identify_business
from argus.classification.classifier import classify_transaction
from argus.classification.schemas import (
    BusinessIdentificationResult,
    ClassificationResult,
    IdentifiedBusiness,
    TransactionInput,
)
from argus.classification.search import DuckDuckGoSearchProvider, SearchResult
from argus.db import get_session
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


@pytest.fixture
def api_client(monkeypatch):
    engine = create_engine(
        "sqlite://",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    SQLModel.metadata.create_all(engine)
    monkeypatch.setattr(main_module, "init_db", lambda: None)

    def override_get_session():
        with Session(engine) as session:
            yield session

    main_module.app.dependency_overrides[get_session] = override_get_session
    try:
        with TestClient(main_module.app) as test_client:
            yield test_client
    finally:
        main_module.app.dependency_overrides.clear()


def test_identify_business_endpoint(api_client: TestClient, monkeypatch) -> None:
    async def fake_identify_business(
        merchant_name: str,
        location: str | None = None,
        coordinates: str | None = None,
        **kwargs,
    ) -> BusinessIdentificationResult:
        return BusinessIdentificationResult(
            identified=True,
            business=IdentifiedBusiness(
                business_name="La Mar",
                location=location or "Barcelona, Spain",
                coordinates="41.3851, 2.1734",
                web="https://lamar.example.com",
                description="Seafood restaurant in Barcelona.",
            ),
        )

    monkeypatch.setattr(api_module, "identify_business", fake_identify_business)

    resp = api_client.post(
        "/api/identify-business",
        json={"merchant_name": "LA MAR", "location": "Barcelona"},
    )
    assert resp.status_code == 200
    body = resp.json()
    assert body["identified"] is True
    assert body["business"]["business_name"] == "La Mar"
    assert body["business"]["coordinates"] == "41.3851, 2.1734"

    bad = api_client.post("/api/identify-business", json={"merchant_name": "   "})
    assert bad.status_code == 422


def test_classify_endpoint_loads_projects_and_tags_from_db(
    api_client: TestClient, monkeypatch
) -> None:
    proj = api_client.post(
        "/api/projects",
        json={"name": "Trip", "assign_rules": "July 2026"},
    ).json()
    tag = api_client.post(
        "/api/tags",
        json={"name": "coffee", "assign_rules": "< 10 EUR"},
    ).json()

    captured: dict = {}

    async def fake_classify(transaction, projects, tags, **kwargs) -> ClassificationResult:
        captured["projects"] = list(projects)
        captured["tags"] = list(tags)
        return ClassificationResult(
            project=projects[0],
            tags=[tags[0]],
            reasoning="Matched DB rules.",
        )

    monkeypatch.setattr(api_module, "classify_transaction", fake_classify)

    resp = api_client.post(
        "/api/classify",
        json={
            "transaction": {
                "date_time": "2026-07-15T09:15:00",
                "merchant_name": "LA MAR",
                "amount": "6.50",
                "currency": "EUR",
            }
        },
    )
    assert resp.status_code == 200
    assert [p.id for p in captured["projects"]] == [proj["id"]]
    assert [t.id for t in captured["tags"]] == [tag["id"]]
    assert resp.json()["project"]["name"] == "Trip"
    assert [t["name"] for t in resp.json()["tags"]] == ["coffee"]


def test_classify_endpoint_accepts_explicit_projects_and_tags(
    api_client: TestClient, monkeypatch
) -> None:
    captured: dict = {}

    async def fake_classify(transaction, projects, tags, *, business=None, **kwargs) -> ClassificationResult:
        captured["projects"] = list(projects)
        captured["tags"] = list(tags)
        captured["business"] = business
        return ClassificationResult(project=projects[0], tags=[tags[0]])

    monkeypatch.setattr(api_module, "classify_transaction", fake_classify)

    resp = api_client.post(
        "/api/classify",
        json={
            "transaction": {
                "date_time": "2026-07-15T13:00:00",
                "merchant_name": "LA MAR",
                "amount": "35.00",
                "currency": "EUR",
            },
            "business": {
                "business_name": "La Mar",
                "location": "Barcelona",
                "coordinates": "41.3851, 2.1734",
                "description": "Seafood restaurant.",
            },
            "projects": [{"id": 7, "name": "Summer Trip"}],
            "tags": [{"id": 3, "name": "restaurant"}],
        },
    )
    assert resp.status_code == 200
    assert captured["business"] is not None
    assert captured["business"].business_name == "La Mar"
    assert [p.id for p in captured["projects"]] == [7]
    assert [t.id for t in captured["tags"]] == [3]


def test_classify_endpoint_empty_db_returns_empty_without_llm(
    api_client: TestClient, monkeypatch
) -> None:
    def fail_build_model(*args, **kwargs):
        raise AssertionError("LLM should not be called when DB has no projects or tags")

    monkeypatch.setattr(classifier_module, "build_openai_model", fail_build_model)

    resp = api_client.post(
        "/api/classify",
        json={
            "transaction": {
                "date_time": "2026-07-15T13:00:00",
                "merchant_name": "LA MAR",
                "amount": "20.00",
            }
        },
    )
    assert resp.status_code == 200
    assert resp.json() == {"project": None, "tags": [], "reasoning": None}


def test_classify_endpoint_blank_merchant_returns_422(api_client: TestClient) -> None:
    resp = api_client.post(
        "/api/classify",
        json={
            "transaction": {
                "date_time": "2026-07-15T13:00:00",
                "merchant_name": "   ",
                "amount": "20.00",
            }
        },
    )
    assert resp.status_code == 422


def test_business_identification_result_enforces_invariant() -> None:
    biz = IdentifiedBusiness(
        business_name="La Mar",
        description="Seafood restaurant.",
    )
    with pytest.raises(ValidationError):
        BusinessIdentificationResult(identified=True, business=None)
    with pytest.raises(ValidationError):
        BusinessIdentificationResult(identified=False, business=biz)
    with pytest.raises(ValidationError):
        IdentifiedBusiness(business_name="   ", description="Valid description.")
    with pytest.raises(ValidationError):
        IdentifiedBusiness(business_name="La Mar", description="   ")


def test_identify_business_preserves_caller_location_and_coordinates() -> None:
    provider = FakeSearchProvider()

    def fake_llm(messages: list[ModelMessage], info: AgentInfo) -> ModelResponse:
        return ModelResponse(
            parts=[
                ToolCallPart(
                    "final_result",
                    {
                        "identified": True,
                        "business": {
                            "business_name": "La Mar",
                            "location": None,
                            "coordinates": None,
                            "web": "https://lamar.example.com",
                            "description": "Seafood restaurant.",
                        },
                    },
                )
            ]
        )

    result = asyncio.run(
        identify_business(
            "LA MAR",
            location="  Barcelona, Spain  ",
            coordinates="  41.3851, 2.1734  ",
            search_provider=provider,
            model=FunctionModel(fake_llm),
        )
    )
    assert result.identified is True
    assert result.business is not None
    assert result.business.location == "Barcelona, Spain"
    assert result.business.coordinates == "41.3851, 2.1734"


def test_duckduckgo_provider_returns_empty_list_on_no_results_exception(monkeypatch) -> None:
    from ddgs.exceptions import DDGSException

    class EmptyDDGS:
        def text(self, query: str, max_results: int = 5):
            raise DDGSException("No results found.")

    monkeypatch.setattr("argus.classification.search.DDGS", EmptyDDGS)
    provider = DuckDuckGoSearchProvider()
    assert asyncio.run(provider.search("nonexistent xyzzy 99999")) == []


def test_business_identification_result_parses_json_string_business() -> None:
    res = BusinessIdentificationResult.model_validate(
        {
            "identified": True,
            "business": '{"business_name": "Corner Cafe", "description": "A small coffee shop."}',
        }
    )
    assert res.business is not None
    assert res.business.business_name == "Corner Cafe"

    unidentified = BusinessIdentificationResult.model_validate({"identified": False, "business": "null"})
    assert unidentified.business is None

    with pytest.raises(ValidationError):
        BusinessIdentificationResult.model_validate({"identified": True, "business": "not json"})


def test_identify_business_accepts_string_wrapped_business_from_model() -> None:
    def fake_llm(messages: list[ModelMessage], info: AgentInfo) -> ModelResponse:
        return ModelResponse(
            parts=[
                ToolCallPart(
                    "final_result",
                    {
                        "identified": True,
                        "business": '{"business_name": "Corner Cafe", "description": "A small coffee shop."}',
                    },
                )
            ]
        )

    result = asyncio.run(identify_business("CORNER CAFE", model=FunctionModel(fake_llm)))
    assert result.identified is True
    assert result.business is not None
    assert result.business.business_name == "Corner Cafe"
