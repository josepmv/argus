from collections.abc import Sequence

from pydantic import BaseModel, Field
from pydantic_ai import Agent, UsageLimits
from pydantic_ai.models import Model

from argus.ai import build_openai_model
from argus.classification.schemas import (
    ClassificationResult,
    IdentifiedBusiness,
    TransactionInput,
)
from argus.config import settings
from argus.models import ProjectRead, TagRead

_INSTRUCTIONS = """\
You classify personal finance transactions into at most ONE Project and zero or more Tags.

Guidelines:
- Evaluate ALL provided transaction details: date/time, merchant name, amount (and currency),
  and any optional location or coordinates.
- If an Identified Business profile is provided, use its business name, location, coordinates,
  website, and description together with the transaction details.
- Follow each Project's and Tag's `description` and `assign_rules` carefully—including rules
  based on dates/date ranges (e.g., trip periods) and amount thresholds (e.g., `< 10 EUR` vs
  `>= 10 EUR`).
- Return ONLY IDs that exist in the provided Candidate Projects and Candidate Tags lists.
- If no Project clearly applies, return `project_id=None`.
- If no Tags clearly apply, return `tag_ids=[]`.
- Provide a brief `reasoning` explaining your assignment.
"""


class _RawClassification(BaseModel):
    project_id: int | None = None
    tag_ids: list[int] = Field(default_factory=list)
    reasoning: str | None = None


def _format_candidates(
    title: str,
    items: Sequence[ProjectRead] | Sequence[TagRead],
) -> list[str]:
    if not items:
        return [f"{title}: (none)"]
    lines = [f"{title}:"]
    for item in items:
        parts = [f"- id={item.id} | name={item.name}"]
        if item.description:
            parts.append(f"description={item.description}")
        if item.assign_rules:
            parts.append(f"assign_rules={item.assign_rules}")
        lines.append(" | ".join(parts))
    return lines


def _build_prompt(
    transaction: TransactionInput,
    projects: Sequence[ProjectRead],
    tags: Sequence[TagRead],
    business: IdentifiedBusiness | None,
) -> str:
    amount_str = (
        f"{transaction.amount} {transaction.currency}"
        if transaction.currency
        else f"{transaction.amount}"
    )
    lines = [
        "Transaction:",
        f"- date_time: {transaction.date_time.isoformat()}",
        f"- merchant_name: {transaction.merchant_name}",
        f"- amount: {amount_str}",
    ]
    if transaction.location:
        lines.append(f"- location: {transaction.location}")
    if transaction.coordinates:
        lines.append(f"- coordinates: {transaction.coordinates}")

    if business is not None:
        lines.extend(
            [
                "",
                "Identified Business:",
                f"- business_name: {business.business_name}",
                f"- description: {business.description}",
            ]
        )
        if business.location:
            lines.append(f"- location: {business.location}")
        if business.coordinates:
            lines.append(f"- coordinates: {business.coordinates}")
        if business.web:
            lines.append(f"- web: {business.web}")

    lines.append("")
    lines.extend(_format_candidates("Candidate Projects", projects))
    lines.append("")
    lines.extend(_format_candidates("Candidate Tags", tags))
    return "\n".join(lines)


async def classify_transaction(
    transaction: TransactionInput,
    projects: Sequence[ProjectRead],
    tags: Sequence[TagRead],
    *,
    business: IdentifiedBusiness | None = None,
    model: Model | None = None,
    base_url: str | None = None,
    api_key: str | None = None,
    model_name: str | None = None,
) -> ClassificationResult:
    if not projects and not tags:
        return ClassificationResult()

    resolved_model = model
    if resolved_model is None:
        resolved_model, _, _ = build_openai_model(
            base_url=base_url,
            api_key=api_key,
            model_name=model_name,
        )

    agent: Agent[None, _RawClassification] = Agent(
        resolved_model,
        output_type=_RawClassification,
        instructions=_INSTRUCTIONS,
    )

    prompt = _build_prompt(transaction, projects, tags, business)
    run_result = await agent.run(
        prompt,
        usage_limits=UsageLimits(request_limit=settings.agent_request_limit),
    )
    raw = run_result.output

    projects_by_id = {project.id: project for project in projects}
    tags_by_id = {tag.id: tag for tag in tags}

    matched_project = (
        projects_by_id.get(raw.project_id) if raw.project_id is not None else None
    )

    seen_tag_ids: set[int] = set()
    matched_tags: list[TagRead] = []
    for tag_id in raw.tag_ids:
        if tag_id in seen_tag_ids:
            continue
        tag = tags_by_id.get(tag_id)
        if tag is not None:
            seen_tag_ids.add(tag_id)
            matched_tags.append(tag)

    return ClassificationResult(
        project=matched_project,
        tags=matched_tags,
        reasoning=raw.reasoning,
    )
