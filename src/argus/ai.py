from pydantic_ai import Agent
from pydantic_ai.models.openai import OpenAIChatModel
from pydantic_ai.providers.openai import OpenAIProvider

from argus.config import settings
from argus.models import AskResponse


async def ask_llm(
    prompt: str,
    base_url: str | None = None,
    api_key: str | None = None,
    model_name: str | None = None,
) -> AskResponse:
    resolved_base_url = (base_url or settings.openai_base_url).strip()
    resolved_api_key = (api_key or settings.openai_api_key).strip()
    resolved_model = (model_name or settings.openai_model).strip()

    provider = OpenAIProvider(base_url=resolved_base_url, api_key=resolved_api_key)
    model = OpenAIChatModel(resolved_model, provider=provider)
    agent = Agent(model, instructions="You are a concise, helpful assistant.")

    result = await agent.run(prompt)
    return AskResponse(
        prompt=prompt,
        model=resolved_model,
        base_url=resolved_base_url,
        answer=str(result.output),
    )
