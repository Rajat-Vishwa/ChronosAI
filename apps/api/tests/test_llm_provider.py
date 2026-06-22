from chronos.analysis.llm import AzureOpenAIResponsesProvider, MockLLMProvider, get_llm_provider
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
    )

    provider = get_llm_provider(settings)

    assert isinstance(provider, MockLLMProvider)
