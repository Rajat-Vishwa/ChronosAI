from chronos.analysis.llm import (
    AzureOpenAIAgentProvider,
    AzureOpenAIResponsesProvider,
    MockLLMProvider,
    get_agent_llm_provider,
    get_llm_provider,
)
from chronos.config import Settings


def test_azure_provider_selected_when_configured() -> None:
    settings = Settings(
        CHRONOS_LLM_PROVIDER="azure_openai",
        AZURE_OPENAI_API_KEY="test-key",
        AZURE_OPENAI_ENDPOINT="https://example.cognitiveservices.azure.com/",
        AZURE_OPENAI_DEPLOYMENT="gpt-test",
    )

    provider = get_llm_provider(settings)

    assert isinstance(provider, AzureOpenAIResponsesProvider)


def test_missing_azure_config_falls_back_to_mock() -> None:
    settings = Settings(
        CHRONOS_LLM_PROVIDER="azure_openai",
        AZURE_OPENAI_API_KEY="",
        AZURE_OPENAI_ENDPOINT="",
        AZURE_OPENAI_DEPLOYMENT="",
        AZURE_OPENAI_HEAVY_API_KEY="",
        AZURE_OPENAI_HEAVY_ENDPOINT="",
        AZURE_OPENAI_HEAVY_DEPLOYMENT="",
    )

    provider = get_llm_provider(settings)

    assert isinstance(provider, MockLLMProvider)


def test_chat_provider_can_use_heavy_azure_configuration() -> None:
    settings = Settings(
        CHRONOS_LLM_PROVIDER="azure_openai",
        AZURE_OPENAI_API_KEY="",
        AZURE_OPENAI_ENDPOINT="",
        AZURE_OPENAI_DEPLOYMENT="",
        AZURE_OPENAI_HEAVY_API_KEY="test-key",
        AZURE_OPENAI_HEAVY_ENDPOINT="https://example.cognitiveservices.azure.com/",
        AZURE_OPENAI_HEAVY_DEPLOYMENT="gpt-heavy",
    )

    provider = get_llm_provider(settings)

    assert isinstance(provider, AzureOpenAIResponsesProvider)


def test_agent_provider_uses_heavy_azure_configuration() -> None:
    settings = Settings(
        CHRONOS_LLM_PROVIDER="azure_openai",
        AZURE_OPENAI_HEAVY_API_KEY="test-key",
        AZURE_OPENAI_HEAVY_ENDPOINT="https://example.cognitiveservices.azure.com/",
        AZURE_OPENAI_HEAVY_DEPLOYMENT="gpt-heavy",
    )

    provider = get_agent_llm_provider(settings)

    assert isinstance(provider, AzureOpenAIAgentProvider)
