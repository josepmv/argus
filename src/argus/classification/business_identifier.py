from dataclasses import dataclass

from pydantic_ai import Agent, RunContext, UsageLimits
from pydantic_ai.models import Model

from argus.ai import build_openai_model
from argus.classification.schemas import BusinessIdentificationResult
from argus.classification.search import DuckDuckGoSearchProvider, SearchProvider, SearchResult
from argus.config import settings

_INSTRUCTIONS = """\
You identify real-world businesses from bank or credit card transaction merchant names.
You have a `web_search` tool and may issue multiple refined queries when merchant strings
are abbreviated, cryptic, or include payment processor prefixes (e.g., "SQ *", "PAYPAL *",
store numbers, or city codes).

Search guidelines:
- First search for the merchant name alone. Do not add words like "merchant" or guess a
  category (restaurant, shop, ...) that the name does not suggest.
- Use any provided location or coordinates to disambiguate local businesses.
- If the first search is ambiguous, refine your query (for example by stripping processor
  prefixes or adding the city/address).
- Stop searching as soon as you have found the business's official website.
- For chains with many stores, do not look for a headquarters or a specific store; leave
  `location` empty unless a location hint was given.
- Do not look up coordinates.

When you identify the business with reasonable confidence, return `identified=true` with:
  - `business_name`: clean official business name
  - `location`: completed address, city, and country if found (or preserve the input location)
  - `web`: official website URL if found
  - `description`: a concise paragraph describing what the business is and what it sells/offers
If you cannot reliably identify the business, return `identified=false` and `business=null`.
If the results show different businesses with the same name and nothing in the transaction
tells them apart, do not mix their details (name, location, website, description from
different businesses); return `identified=false` and `business=null`.

Output rules (mandatory):
- When done, you MUST call the `final_result` tool. Never answer in plain text or Markdown.
- `business` must be a JSON object, not a string. Correct:
  {"identified": true, "business": {"business_name": "...", "description": "..."}}
  Wrong: {"identified": true, "business": "{\\"business_name\\": ...}"}
- If unsure, call `final_result` with {"identified": false, "business": null}.
- Keep your reasoning brief.
"""


@dataclass
class BusinessSearchDeps:
    search_provider: SearchProvider
    max_search_queries: int
    max_results: int
    queries_used: int = 0


def _format_results(results: list[SearchResult]) -> str:
    if not results:
        return "No search results found."
    lines: list[str] = []
    for idx, item in enumerate(results, start=1):
        lines.append(f"{idx}. {item.title}\n   URL: {item.url}\n   Snippet: {item.snippet}")
    return "\n".join(lines)


def _build_prompt(
    merchant_name: str,
    location: str | None,
    coordinates: str | None,
) -> str:
    lines = [f"Merchant name: {merchant_name}"]
    if location:
        lines.append(f"Location hint: {location}")
    if coordinates:
        lines.append(f"Coordinates: {coordinates}")
    lines.append("Identify this business and complete its details.")
    return "\n".join(lines)


async def identify_business(
    merchant_name: str,
    location: str | None = None,
    coordinates: str | None = None,
    *,
    search_provider: SearchProvider | None = None,
    max_search_queries: int | None = None,
    model: Model | None = None,
    base_url: str | None = None,
    api_key: str | None = None,
    model_name: str | None = None,
) -> BusinessIdentificationResult:
    cleaned_merchant = merchant_name.strip()
    if not cleaned_merchant:
        raise ValueError("merchant_name cannot be empty")

    resolved_model = model
    if resolved_model is None:
        resolved_model, _, _ = build_openai_model(
            base_url=base_url,
            api_key=api_key,
            model_name=model_name,
        )

    provider = search_provider or DuckDuckGoSearchProvider()
    query_limit = settings.max_search_queries if max_search_queries is None else max_search_queries
    deps = BusinessSearchDeps(
        search_provider=provider,
        max_search_queries=max(0, query_limit),
        max_results=settings.search_max_results,
    )

    agent: Agent[BusinessSearchDeps, BusinessIdentificationResult] = Agent(
        resolved_model,
        deps_type=BusinessSearchDeps,
        output_type=BusinessIdentificationResult,
        instructions=_INSTRUCTIONS,
    )

    @agent.tool
    async def web_search(ctx: RunContext[BusinessSearchDeps], query: str) -> str:
        """Search the web for information about a merchant or business."""
        if ctx.deps.queries_used >= ctx.deps.max_search_queries:
            return "Search limit reached; answer using the information gathered so far."
        ctx.deps.queries_used += 1
        try:
            results = await ctx.deps.search_provider.search(
                query,
                max_results=ctx.deps.max_results,
            )
        except Exception as exc:
            return f"Search failed: {exc}"
        return _format_results(results)

    cleaned_location = location.strip() if location and location.strip() else None
    cleaned_coordinates = coordinates.strip() if coordinates and coordinates.strip() else None
    prompt = _build_prompt(
        cleaned_merchant,
        cleaned_location,
        cleaned_coordinates,
    )
    run_result = await agent.run(
        prompt,
        deps=deps,
        usage_limits=UsageLimits(request_limit=settings.agent_request_limit),
    )
    output = run_result.output
    if output.identified and output.business is not None:
        updates: dict[str, str] = {}
        if output.business.location is None and cleaned_location is not None:
            updates["location"] = cleaned_location
        if output.business.coordinates is None and cleaned_coordinates is not None:
            updates["coordinates"] = cleaned_coordinates
        if updates:
            output = output.model_copy(
                update={"business": output.business.model_copy(update=updates)}
            )
    return output
