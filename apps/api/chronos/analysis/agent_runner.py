from __future__ import annotations

import json
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path
from time import perf_counter

from chronos.analysis.analyzer import AnalysisResult, EvidenceCandidate, FeatureFinding
from chronos.analysis.context import build_agent_context
from chronos.analysis.llm import AgentLLMProvider, get_agent_llm_provider
from chronos.config import Settings
from chronos.evidence_guard import claim_supported_by_evidence, claim_text_from_value
from chronos.memory_index import build_evidence_memory_index


PROMPT_DIR = Path(__file__).with_name("prompts")


@dataclass(frozen=True)
class AgentSpec:
    name: str
    tier: str
    prompt_file: str


REPOSITORY_AGENT_SPECS = [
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

MEMORY_AGENT_SPECS = [
    AgentSpec("career_synthesis_agent", "heavy", "career_synthesis_agent.md"),
    AgentSpec("career_chat_agent", "heavy", "career_chat_agent.md"),
    AgentSpec("career_output_agent", "heavy", "career_output_agent.md"),
]

AGENT_SPECS = REPOSITORY_AGENT_SPECS


def get_agent_catalog(include_prompts: bool = True) -> list[dict]:
    return [
        {
            "name": spec.name,
            "label": spec.name.replace("_", " ").title(),
            "tier": spec.tier,
            "prompt_file": spec.prompt_file,
            "prompt": _load_prompt(spec) if include_prompts else None,
        }
        for spec in [*REPOSITORY_AGENT_SPECS, *MEMORY_AGENT_SPECS]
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
    evidence_by_id = {item.local_id: item for item in result.evidence}
    provider = provider or get_agent_llm_provider(settings)
    provider_name = provider.__class__.__name__

    for spec in REPOSITORY_AGENT_SPECS:
        prompt = _load_prompt(spec)
        payload = {
            **context,
            "agent": {"name": spec.name, "tier": spec.tier},
            "schema": _schema_hint(spec.name),
        }
        started_at = _now_iso()
        started = perf_counter()
        try:
            response = provider.generate_json(prompt, payload, spec.tier)
        except Exception as exc:
            _append_agent_error(result, spec, exc)
            _append_agent_run_trace(
                result,
                spec,
                status="failed",
                started_at=started_at,
                duration_ms=_duration_ms(started),
                provider_name=provider_name,
                input_evidence_count=len(context["evidence"]),
                input_file_count=len(context["files"]),
                error=str(exc),
            )
            continue
        merge_stats = _merge_response(result, spec.name, response, allowed_ids, evidence_by_id)
        trace_evidence_local_id = _append_agent_trace(result, spec, response)
        _append_agent_run_trace(
            result,
            spec,
            status="completed",
            started_at=started_at,
            duration_ms=_duration_ms(started),
            provider_name=provider_name,
            input_evidence_count=len(context["evidence"]),
            input_file_count=len(context["files"]),
            cited_evidence_local_ids=_collect_valid_evidence_ids(response, allowed_ids),
            trace_evidence_local_id=trace_evidence_local_id,
            merge_stats=merge_stats,
            summary=response.get("summary"),
        )

    _dedupe_result(result)
    return result


def _merge_response(
    result: AnalysisResult,
    agent_name: str,
    response: dict,
    allowed_ids: set[str],
    evidence_by_id: dict[str, EvidenceCandidate],
) -> dict:
    stats = _empty_stats()
    evidence_ids = _valid_ids(response.get("evidence_local_ids", []), allowed_ids)
    if not evidence_ids:
        evidence_ids = _collect_valid_evidence_ids(response, allowed_ids)

    if response.get("purpose") and agent_name == "repository_agent":
        if _claim_supported(response["purpose"], evidence_ids, evidence_by_id):
            result.purpose = str(response["purpose"])[:4000]
            stats["accepted"]["claims"] += 1
        else:
            stats["rejected"]["claims"] += 1
    if response.get("architecture") and agent_name in {"repository_agent", "architecture_agent"}:
        if _claim_supported(response["architecture"], evidence_ids, evidence_by_id):
            result.architecture = str(response["architecture"])[:4000]
            stats["accepted"]["claims"] += 1
        else:
            stats["rejected"]["claims"] += 1
    if response.get("contribution") and agent_name == "contribution_agent":
        if _claim_supported(response["contribution"], evidence_ids, evidence_by_id):
            result.contribution = str(response["contribution"])[:4000]
            stats["accepted"]["claims"] += 1
        else:
            stats["rejected"]["claims"] += 1

    for item in _list(response.get("features")):
        if not isinstance(item, dict):
            stats["rejected"]["features"] += 1
            continue
        ids = _valid_ids(item.get("evidence_local_ids", evidence_ids), allowed_ids)
        if not ids or not _claim_supported(claim_text_from_value(item), ids, evidence_by_id):
            stats["rejected"]["features"] += 1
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
        stats["accepted"]["features"] += 1

    for item in _list(response.get("skills")):
        if not isinstance(item, dict):
            stats["rejected"]["skills"] += 1
            continue
        ids = _valid_ids(item.get("evidence_local_ids", evidence_ids), allowed_ids)
        if not ids or not item.get("name") or not _claim_supported(claim_text_from_value(item), ids, evidence_by_id):
            stats["rejected"]["skills"] += 1
            continue
        result.skills.append(
            {
                "name": str(item["name"])[:120],
                "category": str(item.get("category") or "Technology")[:80],
                "level": str(item.get("level") or "Intermediate")[:40],
                "confidence": _safe_float(item.get("confidence"), default=0.65),
                "evidence_local_ids": ids,
            }
        )
        stats["accepted"]["skills"] += 1

    for item in _list(response.get("timeline")):
        if not isinstance(item, dict):
            stats["rejected"]["timeline"] += 1
            continue
        ids = _valid_ids(item.get("evidence_local_ids", evidence_ids), allowed_ids)
        if not ids or not _claim_supported(claim_text_from_value(item), ids, evidence_by_id):
            stats["rejected"]["timeline"] += 1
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
        stats["accepted"]["timeline"] += 1

    outputs = response.get("outputs")
    if isinstance(outputs, dict):
        sanitized_outputs, output_stats = _sanitize_outputs(outputs, allowed_ids, evidence_by_id)
        stats["accepted"]["outputs"] += output_stats["accepted"]
        stats["rejected"]["outputs"] += output_stats["rejected"]
        if sanitized_outputs:
            result.agent_outputs[agent_name] = sanitized_outputs
    return stats


def _append_agent_trace(result: AnalysisResult, spec: AgentSpec, response: dict) -> str:
    ids = _list(response.get("evidence_local_ids"))
    summary = response.get("summary") or response.get("purpose") or f"{spec.name} completed."
    candidate = EvidenceCandidate(
        kind="agent_analysis",
        title=f"{spec.name.replace('_', ' ').title()} output",
        summary=str(summary)[:1000],
        source_id=spec.name,
        snippet=json.dumps(response, indent=2, default=str)[:5000],
        metadata={"agent_name": spec.name, "tier": spec.tier, "input_evidence_local_ids": ids},
    )
    result.evidence.append(candidate)
    return candidate.local_id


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


def _append_agent_run_trace(
    result: AnalysisResult,
    spec: AgentSpec,
    *,
    status: str,
    started_at: str,
    duration_ms: int,
    provider_name: str,
    input_evidence_count: int,
    input_file_count: int,
    cited_evidence_local_ids: list[str] | None = None,
    trace_evidence_local_id: str | None = None,
    merge_stats: dict | None = None,
    summary: str | None = None,
    error: str | None = None,
) -> None:
    result.agent_traces.append(
        {
            "type": "agent",
            "agent": spec.name,
            "label": spec.name.replace("_", " ").title(),
            "tier": spec.tier,
            "status": status,
            "provider": provider_name,
            "started_at": started_at,
            "finished_at": _now_iso(),
            "duration_ms": duration_ms,
            "input_evidence_count": input_evidence_count,
            "input_file_count": input_file_count,
            "cited_evidence_local_ids": cited_evidence_local_ids or [],
            "trace_evidence_local_id": trace_evidence_local_id,
            "accepted": (merge_stats or _empty_stats())["accepted"],
            "rejected": (merge_stats or _empty_stats())["rejected"],
            "summary": str(summary)[:500] if summary else None,
            "error": str(error)[:1000] if error else None,
        }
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
        string_value = str(value)
        if string_value in allowed_ids and string_value not in ids:
            ids.append(string_value)
    return ids


def _list(value) -> list:
    if isinstance(value, list):
        return value
    return []


def _collect_valid_evidence_ids(value, allowed_ids: set[str]) -> list[str]:
    ids: list[str] = []

    def walk(nested) -> None:
        if isinstance(nested, dict):
            for key, item in nested.items():
                if key in {"evidence_local_ids", "evidence_ids"}:
                    for evidence_id in _valid_ids(item, allowed_ids):
                        if evidence_id not in ids:
                            ids.append(evidence_id)
                else:
                    walk(item)
        elif isinstance(nested, list):
            for item in nested:
                walk(item)

    walk(value)
    return ids


def _sanitize_outputs(
    outputs: dict,
    allowed_ids: set[str],
    evidence_by_id: dict[str, EvidenceCandidate],
) -> tuple[dict, dict[str, int]]:
    sanitized: dict = {}
    stats = {"accepted": 0, "rejected": 0}

    for key in ("resume_bullets", "star_stories", "portfolio_descriptions"):
        kept = []
        for item in _list(outputs.get(key)):
            if not isinstance(item, dict):
                stats["rejected"] += 1
                continue
            ids = _valid_ids(item.get("evidence_local_ids") or item.get("evidence_ids"), allowed_ids)
            if not ids or not _claim_supported(claim_text_from_value(item), ids, evidence_by_id):
                stats["rejected"] += 1
                continue
            clean = dict(item)
            clean.pop("evidence_ids", None)
            clean["evidence_local_ids"] = ids
            kept.append(clean)
            stats["accepted"] += 1
        if kept:
            sanitized[key] = kept

    for key in ("linkedin_section", "interview_prep"):
        item = outputs.get(key)
        if item is None:
            continue
        if not isinstance(item, dict):
            stats["rejected"] += 1
            continue
        ids = _valid_ids(item.get("evidence_local_ids") or item.get("evidence_ids"), allowed_ids)
        if not ids or not _claim_supported(claim_text_from_value(item), ids, evidence_by_id):
            stats["rejected"] += 1
            continue
        clean = dict(item)
        clean.pop("evidence_ids", None)
        clean["evidence_local_ids"] = ids
        sanitized[key] = clean
        stats["accepted"] += 1

    return sanitized, stats


def _claim_supported(
    claim: str,
    evidence_ids: list[str],
    evidence_by_id: dict[str, EvidenceCandidate],
) -> bool:
    evidence = [evidence_by_id[evidence_id] for evidence_id in evidence_ids if evidence_id in evidence_by_id]
    if not evidence:
        return False
    evidence_texts = [
        " ".join(
            str(value or "")
            for value in (
                item.kind,
                item.title,
                item.summary,
                item.file_path,
                item.commit_sha,
                item.snippet,
                item.metadata,
            )
        )
        for item in evidence
    ]
    terms = []
    for item in evidence:
        terms.extend(
            build_evidence_memory_index(
                kind=item.kind,
                title=item.title,
                summary=item.summary,
                file_path=item.file_path,
                commit_sha=item.commit_sha,
                snippet=item.snippet,
                metadata=item.metadata,
            ).terms
        )
    return claim_supported_by_evidence(str(claim), evidence_texts, terms)


def _empty_stats() -> dict:
    return {
        "accepted": {"claims": 0, "features": 0, "skills": 0, "timeline": 0, "outputs": 0},
        "rejected": {"claims": 0, "features": 0, "skills": 0, "timeline": 0, "outputs": 0},
    }


def _safe_float(value, default: float) -> float:
    try:
        return float(value)
    except (TypeError, ValueError):
        return default


def _duration_ms(started: float) -> int:
    return max(0, int((perf_counter() - started) * 1000))


def _now_iso() -> str:
    return datetime.now(UTC).replace(tzinfo=None).isoformat()
