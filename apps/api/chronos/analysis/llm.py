from __future__ import annotations

import json
from typing import Protocol

from openai import AzureOpenAI, OpenAI

from chronos.config import Settings


class LLMProvider(Protocol):
    def answer(self, prompt: str, evidence_context: list[dict]) -> str:
        ...


class MockLLMProvider:
    def answer(self, prompt: str, evidence_context: list[dict]) -> str:
        if not evidence_context:
            return "I do not have enough evidence yet. Run an analysis job first."
        lines = [
            "Based on the analyzed evidence, your strongest story is that you turned codebase artifacts into concrete engineering outcomes.",
            "Relevant evidence:",
        ]
        for item in evidence_context[:5]:
            lines.append(f"- {item['id']}: {item['title']}")
        return "\n".join(lines)


class OpenAIResponsesProvider:
    def __init__(self, settings: Settings) -> None:
        if not settings.openai_api_key:
            raise ValueError("OPENAI_API_KEY is required for OpenAIResponsesProvider")
        self.client = OpenAI(api_key=settings.openai_api_key)
        self.model = settings.openai_model

    def answer(self, prompt: str, evidence_context: list[dict]) -> str:
        model = self.model
        if not model:
            return MockLLMProvider().answer(prompt, evidence_context)
        response = self.client.responses.create(
            model=model,
            input=[
                {
                    "role": "developer",
                    "content": (
                        "You are Chronos AI. Answer career questions only from the provided evidence. "
                        "Cite evidence IDs inline. If evidence is missing, say what analysis is needed."
                    ),
                },
                {
                    "role": "user",
                    "content": json.dumps(
                        {"question": prompt, "evidence": evidence_context[:20]},
                        default=str,
                    ),
                },
            ],
        )
        return response.output_text


class AzureOpenAIResponsesProvider:
    def __init__(self, settings: Settings) -> None:
        if not settings.azure_openai_api_key:
            raise ValueError("AZURE_OPENAI_API_KEY is required for AzureOpenAIResponsesProvider")
        if not settings.azure_openai_endpoint:
            raise ValueError("AZURE_OPENAI_ENDPOINT is required for AzureOpenAIResponsesProvider")
        deployment = settings.azure_openai_deployment or settings.azure_openai_model
        if not deployment:
            raise ValueError("AZURE_OPENAI_DEPLOYMENT is required for AzureOpenAIResponsesProvider")

        self.client = AzureOpenAI(
            api_key=settings.azure_openai_api_key,
            azure_endpoint=settings.azure_openai_endpoint.rstrip("/"),
            api_version=settings.azure_openai_api_version,
        )
        self.deployment = deployment

    def answer(self, prompt: str, evidence_context: list[dict]) -> str:
        response = self.client.responses.create(
            model=self.deployment,
            input=[
                {
                    "role": "developer",
                    "content": (
                        "You are Chronos AI. Answer career questions only from the provided evidence. "
                        "Cite evidence IDs inline. If evidence is missing, say what analysis is needed."
                    ),
                },
                {
                    "role": "user",
                    "content": json.dumps(
                        {"question": prompt, "evidence": evidence_context[:20]},
                        default=str,
                    ),
                },
            ],
        )
        return response.output_text


def get_llm_provider(settings: Settings) -> LLMProvider:
    provider = settings.llm_provider.lower().replace("-", "_")
    if provider in {"azure", "azure_openai"} and settings.azure_openai_api_key:
        try:
            return AzureOpenAIResponsesProvider(settings)
        except Exception:
            return MockLLMProvider()
    if provider == "openai" and settings.openai_api_key:
        try:
            return OpenAIResponsesProvider(settings)
        except Exception:
            return MockLLMProvider()
    return MockLLMProvider()
