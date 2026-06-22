from __future__ import annotations

import json
import re
from typing import Protocol

from openai import AzureOpenAI, OpenAI

from chronos.config import Settings


class LLMProvider(Protocol):
    def answer(self, prompt: str, evidence_context: list[dict]) -> str:
        ...


class AgentLLMProvider(Protocol):
    def generate_json(self, system_prompt: str, payload: dict, tier: str) -> dict:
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

    def generate_json(self, system_prompt: str, payload: dict, tier: str) -> dict:
        evidence = payload.get("evidence", [])
        files = payload.get("files", [])
        stack = payload.get("deterministic_analysis", {}).get("tech_stack", [])
        repo = payload.get("repository", {}).get("name", "repository")
        ids = [item.get("local_id") or item.get("id") for item in evidence[:5] if item.get("local_id") or item.get("id")]
        file_names = [item.get("path") for item in files[:6] if item.get("path")]
        agent_name = payload.get("agent", {}).get("name")
        if agent_name == "career_chat_agent":
            return {
                "answer": (
                    "Chronos found evidence-backed career memory for this question. "
                    f"The strongest supporting evidence is {', '.join(ids[:3]) or 'not available yet'}."
                ),
                "evidence_ids": ids[:5],
            }
        if agent_name == "career_output_agent":
            output_type = payload.get("requested_output_type", "career_output")
            return {
                "title": f"Evidence-backed {output_type.replace('_', ' ')}",
                "content": [
                    {
                        "text": "Built evidence-backed engineering work from repository artifacts.",
                        "evidence_ids": ids[:3],
                    }
                ],
                "evidence_ids": ids[:3],
            }
        if agent_name == "career_synthesis_agent":
            return {
                "summary": "Chronos synthesized the selected repositories into one evidence-backed career memory.",
                "positioning": "Evidence-backed software engineer with cross-repository project delivery.",
                "themes": [
                    {
                        "title": "Repository-backed engineering delivery",
                        "summary": "Built and evolved software across the selected repositories.",
                        "evidence_ids": ids[:3],
                    }
                ],
                "outputs": {
                    "resume_bullets": [
                        {
                            "text": "Built evidence-backed software across selected repositories.",
                            "evidence_ids": ids[:3],
                        }
                    ],
                    "linkedin_section": {
                        "headline": "Software engineer with evidence-backed project delivery",
                        "summary": "Built repository-backed systems with traceable code and delivery evidence.",
                        "evidence_ids": ids[:3],
                    },
                },
                "evidence_ids": ids[:3],
            }
        return {
            "summary": f"Mock agent analysis for {repo} based on {len(evidence)} evidence items.",
            "purpose": payload.get("repository", {}).get("description") or f"{repo} software project",
            "architecture": f"AI agent reviewed {', '.join(file_names) or 'repository evidence'} and stack {', '.join(stack) or 'unknown stack'}.",
            "contribution": "Contribution inferred from evidence-backed code ownership, changed files, and implemented modules.",
            "features": [
                {
                    "title": "Evidence-backed engineering work",
                    "summary": f"Built and evolved {repo} across {', '.join(stack[:4]) or 'the detected stack'}.",
                    "category": "AI Agent",
                    "technologies": stack[:5],
                    "evidence_local_ids": ids,
                }
            ],
            "skills": [
                {
                    "name": tech,
                    "category": "Technology",
                    "level": "Intermediate",
                    "confidence": 0.65,
                    "evidence_local_ids": ids[:3],
                }
                for tech in stack[:6]
            ],
            "timeline": [],
            "outputs": {},
            "evidence_local_ids": ids,
        }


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
        generic_deployment = settings.azure_openai_deployment or settings.azure_openai_model
        use_heavy_fallback = not (
            settings.azure_openai_api_key and settings.azure_openai_endpoint and generic_deployment
        )
        if use_heavy_fallback:
            api_key = settings.azure_openai_heavy_api_key or settings.azure_openai_api_key
            endpoint = settings.azure_openai_heavy_endpoint or settings.azure_openai_endpoint
            api_version = settings.azure_openai_heavy_api_version or settings.azure_openai_api_version
            deployment = settings.azure_openai_heavy_deployment or generic_deployment
        else:
            api_key = settings.azure_openai_api_key
            endpoint = settings.azure_openai_endpoint
            api_version = settings.azure_openai_api_version
            deployment = generic_deployment

        if not api_key:
            raise ValueError("AZURE_OPENAI_API_KEY is required for AzureOpenAIResponsesProvider")
        if not endpoint:
            raise ValueError("AZURE_OPENAI_ENDPOINT is required for AzureOpenAIResponsesProvider")
        if not deployment:
            raise ValueError("AZURE_OPENAI_DEPLOYMENT is required for AzureOpenAIResponsesProvider")

        self.client = AzureOpenAI(
            api_key=api_key,
            azure_endpoint=endpoint.rstrip("/"),
            api_version=api_version,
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


class AzureOpenAIAgentProvider:
    def __init__(self, settings: Settings) -> None:
        heavy_key = settings.azure_openai_heavy_api_key or settings.azure_openai_api_key
        heavy_endpoint = settings.azure_openai_heavy_endpoint or settings.azure_openai_endpoint
        heavy_version = settings.azure_openai_heavy_api_version or settings.azure_openai_api_version
        heavy_deployment = settings.azure_openai_heavy_deployment or settings.azure_openai_deployment

        light_key = settings.azure_openai_light_api_key
        light_endpoint = settings.azure_openai_light_endpoint
        light_deployment = settings.azure_openai_light_deployment

        if not heavy_key or not heavy_endpoint or not heavy_deployment:
            raise ValueError("Heavy Azure OpenAI configuration is required for agent analysis")

        self.heavy_client = AzureOpenAI(
            api_key=heavy_key,
            azure_endpoint=heavy_endpoint.rstrip("/"),
            api_version=heavy_version,
        )
        self.heavy_deployment = heavy_deployment

        self.light_client = None
        self.light_deployment = None
        if light_key and light_endpoint and light_deployment:
            self.light_client = AzureOpenAI(
                api_key=light_key,
                azure_endpoint=light_endpoint.rstrip("/"),
                api_version=settings.azure_openai_light_api_version,
            )
            self.light_deployment = light_deployment

    def generate_json(self, system_prompt: str, payload: dict, tier: str) -> dict:
        if tier == "light" and self.light_client and self.light_deployment:
            response = self.light_client.chat.completions.create(
                model=self.light_deployment,
                messages=[
                    {"role": "system", "content": system_prompt},
                    {"role": "user", "content": json.dumps(payload, default=str)},
                ],
                response_format={"type": "json_object"},
            )
            content = response.choices[0].message.content or "{}"
            return _parse_json_object(content)

        response = self.heavy_client.responses.create(
            model=self.heavy_deployment,
            input=[
                {"role": "developer", "content": system_prompt},
                {"role": "user", "content": json.dumps(payload, default=str)},
            ],
        )
        return _parse_json_object(response.output_text)


def get_llm_provider(settings: Settings) -> LLMProvider:
    provider = settings.llm_provider.lower().replace("-", "_")
    if provider in {"azure", "azure_openai"} and (
        settings.azure_openai_api_key or settings.azure_openai_heavy_api_key
    ):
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


def get_agent_llm_provider(settings: Settings) -> AgentLLMProvider:
    provider = settings.llm_provider.lower().replace("-", "_")
    if provider in {"azure", "azure_openai"}:
        try:
            return AzureOpenAIAgentProvider(settings)
        except Exception:
            return MockLLMProvider()
    return MockLLMProvider()


def _parse_json_object(text: str) -> dict:
    try:
        parsed = json.loads(text)
        return parsed if isinstance(parsed, dict) else {}
    except json.JSONDecodeError:
        match = re.search(r"\{.*\}", text, flags=re.DOTALL)
        if not match:
            return {}
        try:
            parsed = json.loads(match.group(0))
            return parsed if isinstance(parsed, dict) else {}
        except json.JSONDecodeError:
            return {}
