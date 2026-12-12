from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=".env", env_file_encoding="utf-8", extra="ignore")

    database_url: str = "sqlite:///./data/argus.db"
    api_base_url: str = "http://127.0.0.1:8000"
    storage_secret: str = "argus-dev-secret"

    # OpenAI-compatible endpoint settings for PydanticAI
    openai_base_url: str = "http://localhost:1235/v1"
    openai_api_key: str = "not-set"
    openai_model: str = "google/gemma-4-e4b"
    llm_timeout_seconds: float = 300.0
    default_prompt: str = "What is Argus in Greek mythology?"
    max_search_queries: int = 4
    search_max_results: int = 5
    agent_request_limit: int = 10


settings = Settings()
