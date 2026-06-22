from functools import lru_cache
from pathlib import Path

from pydantic import Field
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=".env", env_prefix="", extra="ignore")

    app_name: str = Field(default="Chronos AI", alias="CHRONOS_APP_NAME")
    frontend_url: str = Field(default="http://localhost:3000", alias="CHRONOS_FRONTEND_URL")
    api_url: str = Field(default="http://localhost:8000", alias="CHRONOS_API_URL")
    database_url: str = Field(default="sqlite:///./chronos_dev.db", alias="CHRONOS_DATABASE_URL")
    redis_url: str = Field(default="redis://localhost:6379/0", alias="CHRONOS_REDIS_URL")
    analysis_root: Path = Field(default=Path("./var/analysis"), alias="CHRONOS_ANALYSIS_ROOT")
    keep_clones: bool = Field(default=False, alias="CHRONOS_KEEP_CLONES")
    git_clone_depth: int = Field(default=100, alias="CHRONOS_GIT_CLONE_DEPTH")
    github_metadata_max_items: int = Field(default=30, alias="CHRONOS_GITHUB_METADATA_MAX_ITEMS")
    llm_provider: str = Field(default="openai", alias="CHRONOS_LLM_PROVIDER")
    agent_analysis_enabled: bool = Field(default=True, alias="CHRONOS_AGENT_ANALYSIS_ENABLED")
    agent_max_files: int = Field(default=80, alias="CHRONOS_AGENT_MAX_FILES")
    agent_snippet_chars: int = Field(default=2400, alias="CHRONOS_AGENT_SNIPPET_CHARS")

    github_client_id: str | None = Field(default=None, alias="GITHUB_CLIENT_ID")
    github_client_secret: str | None = Field(default=None, alias="GITHUB_CLIENT_SECRET")
    github_token: str | None = Field(default=None, alias="GITHUB_TOKEN")

    openai_api_key: str | None = Field(default=None, alias="OPENAI_API_KEY")
    openai_model: str | None = Field(default=None, alias="OPENAI_MODEL")

    azure_openai_api_key: str | None = Field(default=None, alias="AZURE_OPENAI_API_KEY")
    azure_openai_endpoint: str | None = Field(default=None, alias="AZURE_OPENAI_ENDPOINT")
    azure_openai_api_version: str = Field(
        default="2025-04-01-preview", alias="AZURE_OPENAI_API_VERSION"
    )
    azure_openai_deployment: str | None = Field(default=None, alias="AZURE_OPENAI_DEPLOYMENT")
    azure_openai_model: str | None = Field(default=None, alias="AZURE_OPENAI_MODEL")

    azure_openai_heavy_api_key: str | None = Field(default=None, alias="AZURE_OPENAI_HEAVY_API_KEY")
    azure_openai_heavy_endpoint: str | None = Field(default=None, alias="AZURE_OPENAI_HEAVY_ENDPOINT")
    azure_openai_heavy_api_version: str | None = Field(
        default=None, alias="AZURE_OPENAI_HEAVY_API_VERSION"
    )
    azure_openai_heavy_deployment: str | None = Field(
        default=None, alias="AZURE_OPENAI_HEAVY_DEPLOYMENT"
    )

    azure_openai_light_api_key: str | None = Field(default=None, alias="AZURE_OPENAI_LIGHT_API_KEY")
    azure_openai_light_endpoint: str | None = Field(default=None, alias="AZURE_OPENAI_LIGHT_ENDPOINT")
    azure_openai_light_api_version: str = Field(
        default="2025-01-01-preview", alias="AZURE_OPENAI_LIGHT_API_VERSION"
    )
    azure_openai_light_deployment: str | None = Field(
        default=None, alias="AZURE_OPENAI_LIGHT_DEPLOYMENT"
    )


@lru_cache
def get_settings() -> Settings:
    settings = Settings()
    settings.analysis_root.mkdir(parents=True, exist_ok=True)
    return settings
