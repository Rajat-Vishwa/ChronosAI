from __future__ import annotations

import json
from dataclasses import dataclass
from pathlib import Path

from chronos.analysis.analyzer import AnalysisResult, EvidenceCandidate, FeatureFinding
from chronos.analysis.context import build_agent_context
from chronos.analysis.llm import AgentLLMProvider, get_agent_llm_provider
from chronos.config import Settings


PROMPT_DIR = Path(__file__).with_name("prompts")


@dataclass(frozen=True)
class AgentSpec:
    name: str
    tier: str
    prompt_file: str


AGENT_SPECS = [
    AgentSpec("repository_agent", "heavy", "repository_agent.md"),
    AgentSpec("contribution_agent", "heavy", "contribution_agent.md"),
    AgentSpec("feature_reconstruction_agent", "heavy", "feature_reconstruction_agent.md"),
    AgentSpec("architecture_agent", "heavy", "architecture_agent.md"),
    AgentSpec("devops_agent", "light", "devops_agent.md"),
    AgentSpec("testing_agent", "light", "testing_agent.md"),
    AgentSpec("timeline_agent", "light", "timeline_agent.md"),
    AgentSpec("skill_extraction_agent", "light", "skill_extraction_agent.md"),
    AgentSpec("output_writer_agent", "heavy", "output_writer_agent.md"),
]


def run_repository_agents(
    repo_path: Path,
    result: AnalysisResult,
    settings: Settings,
    provider: AgentLLMProvider | None = None,
) -> AnalysisResult:
    if not settings.agent_analysis_enabled:
        return result

    context = build_agent_context(repo_path, result, settings)
    allowed_ids = {item.local_id for item in result.evidence}
    provider = provider or get_agent_llm_provider(settings)

    for spec in AGENT_SPECS:
        prompt = _load_prompt(spec)
        payload = {
            **context,
            "agent": {"name": spec.name, "tier": spec.tier},
            "schema": _schema_hint(spec.name),
        }
        try:
            response = provider.generate_json(prompt, payload, spec.tier)
        except Exception as exc:
            _append_agent_error(result, spec, exc)
            continue
        _append_agent_trace(result, spec, response)
        _merge_response(result, spec.name, response, allowed_ids)

    _dedupe_result(result)
    return result


def _merge_response(
    result: AnalysisResult,
    agent_name: str,
    response: dict,
    allowed_ids: set[str],
) -> None:
    evidence_ids = _valid_ids(response.get("evidence_local_ids", []), allowed_ids)

    if response.get("purpose") and agent_name == "repository_agent":
        result.purpose = str(response["purpose"])[:4000]
    if response.get("architecture") and agent_name in {"repository_agent", "architecture_agent"}:
        result.architecture = str(response["architecture"])[:4000]
    if response.get("contribution") and agent_name == "contribution_agent":
        result.contribution = str(response["contribution"])[:4000]

    for item in _list(response.get("features")):
        ids = _valid_ids(item.get("evidence_local_ids", evidence_ids), allowed_ids)
        if not ids:
            continue
        result.features.append(
            FeatureFinding(
                title=str(item.get("title") or "AI reconstructed feature")[:240],
                summary=str(item.get("summary") or "")[:1200],
                evidence_local_ids=ids,
                technologies=[str(value) for value in _list(item.get("technologies"))][:10],
                category=str(item.get("category") or agent_name),
            )
        )

    for item in _list(response.get("skills")):
        ids = _valid_ids(item.get("evidence_local_ids", evidence_ids), allowed_ids)
        if not ids or not item.get("name"):
            continue
        result.skills.append(
            {
                "name": str(item["name"])[:120],
                "category": str(item.get("category") or "Technology")[:80],
                "level": str(item.get("level") or "Intermediate")[:40],
                "confidence": float(item.get("confidence") or 0.65),
                "evidence_local_ids": ids,
            }
        )

    for item in _list(response.get("timeline")):
        ids = _valid_ids(item.get("evidence_local_ids", evidence_ids), allowed_ids)
        if not ids:
            continue
        result.timeline.append(
            {
                "title": str(item.get("title") or "AI reconstructed event")[:240],
                "summary": str(item.get("summary") or "")[:1000],
                "period": item.get("period"),
                "technologies": [str(value) for value in _list(item.get("technologies"))][:10],
                "evidence_local_ids": ids,
            }
        )

    outputs = response.get("outputs")
    if isinstance(outputs, dict):
        result.agent_outputs[agent_name] = outputs


def _append_agent_trace(result: AnalysisResult, spec: AgentSpec, response: dict) -> None:
    ids = _list(response.get("evidence_local_ids"))
    summary = response.get("summary") or response.get("purpose") or f"{spec.name} completed."
    result.evidence.append(
        EvidenceCandidate(
            kind="agent_analysis",
            title=f"{spec.name.replace('_', ' ').title()} output",
            summary=str(summary)[:1000],
            source_id=spec.name,
            snippet=json.dumps(response, indent=2, default=str)[:5000],
            metadata={"agent_name": spec.name, "tier": spec.tier, "input_evidence_local_ids": ids},
        )
    )


def _append_agent_error(result: AnalysisResult, spec: AgentSpec, exc: Exception) -> None:
    result.evidence.append(
        EvidenceCandidate(
            kind="agent_error",
            title=f"{spec.name.replace('_', ' ').title()} failed",
            summary=str(exc)[:1000],
            source_id=spec.name,
            metadata={"agent_name": spec.name, "tier": spec.tier},
        )
    )


def _dedupe_result(result: AnalysisResult) -> None:
    seen_features = set()
    features = []
    for feature in result.features:
        key = (feature.title.lower(), tuple(feature.evidence_local_ids))
        if key in seen_features:
            continue
        seen_features.add(key)
        features.append(feature)
    result.features = features[:40]

    seen_skills = {}
    for skill in result.skills:
        key = str(skill.get("name", "")).lower()
        if not key:
            continue
        current = seen_skills.get(key)
        if not current or float(skill.get("confidence", 0)) > float(current.get("confidence", 0)):
            seen_skills[key] = skill
    result.skills = list(seen_skills.values())[:40]
    result.timeline = result.timeline[:60]


def _load_prompt(spec: AgentSpec) -> str:
    return (PROMPT_DIR / spec.prompt_file).read_text(encoding="utf-8")


def _schema_hint(agent_name: str) -> dict:
    base = {
        "agent": agent_name,
        "return": {
            "summary": "short explanation of what the agent concluded",
            "purpose": "optional repository purpose",
            "architecture": "optional architecture explanation",
            "contribution": "optional personal contribution explanation",
            "features": [
                {
                    "title": "feature name",
                    "summary": "evidence-backed feature description",
                    "category": "Backend|Frontend|AI|DevOps|Testing|Data|Security|Other",
                    "technologies": ["technology names"],
                    "evidence_local_ids": ["must be from allowed_evidence_ids"],
                }
            ],
            "skills": [
                {
                    "name": "skill",
                    "category": "Language|Framework|DevOps|Testing|AI|Data",
                    "level": "Beginner|Intermediate|Advanced",
                    "confidence": 0.0,
                    "evidence_local_ids": ["must be from allowed_evidence_ids"],
                }
            ],
            "timeline": [
                {
                    "title": "event title",
                    "summary": "event summary",
                    "period": "YYYY-MM or null",
                    "technologies": ["technology names"],
                    "evidence_local_ids": ["must be from allowed_evidence_ids"],
                }
            ],
            "evidence_local_ids": ["must be from allowed_evidence_ids"],
        },
    }
    if agent_name == "output_writer_agent":
        base["return"]["outputs"] = {
            "resume_bullets": [
                {"text": "bullet text", "evidence_local_ids": ["must be from allowed_evidence_ids"]}
            ],
            "linkedin_section": {
                "headline": "headline",
                "summary": "short summary",
                "evidence_local_ids": ["must be from allowed_evidence_ids"],
            },
            "star_stories": [
                {
                    "situation": "situation",
                    "task": "task",
                    "action": "action",
                    "result": "result",
                    "evidence_local_ids": ["must be from allowed_evidence_ids"],
                }
            ],
            "interview_prep": {
                "answer": "answer",
                "talking_points": ["points"],
                "evidence_local_ids": ["must be from allowed_evidence_ids"],
            },
            "portfolio_descriptions": [
                {
                    "project": "project name",
                    "description": "description",
                    "evidence_local_ids": ["must be from allowed_evidence_ids"],
                }
            ],
        }
    return base


def _valid_ids(values, allowed_ids: set[str]) -> list[str]:
    ids = []
    for value in _list(values):
        if value in allowed_ids and value not in ids:
            ids.append(value)
    return ids


def _list(value) -> list:
    if isinstance(value, list):
        return value
    return []
