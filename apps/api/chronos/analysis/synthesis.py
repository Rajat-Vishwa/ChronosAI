from __future__ import annotations

from datetime import UTC, datetime
from pathlib import Path
from time import perf_counter

from chronos.analysis.llm import AgentLLMProvider, get_agent_llm_provider
from chronos.config import Settings
from chronos.evidence_guard import claim_supported_by_evidence, claim_text_from_value


PROMPT_DIR = Path(__file__).with_name("prompts")


def run_career_synthesis(
    *,
    projects: list[dict],
    skills: list[dict],
    timeline: list[dict],
    evidence: list[dict],
    settings: Settings,
    provider: AgentLLMProvider | None = None,
) -> tuple[list[dict], dict | None]:
    allowed_ids = _allowed_ids(projects, skills, timeline, evidence)
    if not settings.agent_analysis_enabled or not allowed_ids:
        return [], None

    provider = provider or get_agent_llm_provider(settings)
    payload = {
        "agent": {"name": "career_synthesis_agent", "tier": "heavy"},
        "projects": projects,
        "skills": skills,
        "timeline": timeline,
        "evidence": evidence[:80],
        "rules": {
            "evidence_required": True,
            "allowed_evidence_ids": allowed_ids,
            "return_json_only": True,
        },
        "schema": _schema(),
    }
    started_at = _now_iso()
    started = perf_counter()
    try:
        response = provider.generate_json(_load_prompt("career_synthesis_agent.md"), payload, "heavy")
    except Exception as exc:
        return [], _trace(
            status="failed",
            provider_name=provider.__class__.__name__,
            started_at=started_at,
            duration_ms=_duration_ms(started),
            accepted=0,
            rejected=0,
            evidence_count=len(evidence),
            error=str(exc),
        )

    outputs, accepted, rejected = _outputs_from_response(response, set(allowed_ids), _evidence_by_id(evidence))
    trace = _trace(
        status="completed",
        provider_name=provider.__class__.__name__,
        started_at=started_at,
        duration_ms=_duration_ms(started),
        accepted=accepted,
        rejected=rejected,
        evidence_count=len(evidence),
        summary=response.get("summary"),
    )
    return outputs, trace


def _outputs_from_response(
    response: dict,
    allowed_ids: set[str],
    evidence_by_id: dict[str, dict],
) -> tuple[list[dict], int, int]:
    accepted = 0
    rejected = 0
    outputs: list[dict] = []

    synthesis_content = _synthesis_content(response, allowed_ids, evidence_by_id)
    synthesis_evidence_ids = _collect_evidence_ids(synthesis_content, allowed_ids)
    if synthesis_evidence_ids and _claim_supported(
        claim_text_from_value(synthesis_content),
        synthesis_evidence_ids,
        evidence_by_id,
    ):
        outputs.append(
            {
                "type": "agent_career_synthesis",
                "title": "AI career synthesis",
                "content": synthesis_content,
                "evidence_ids": synthesis_evidence_ids,
            }
        )
        accepted += 1
    else:
        rejected += 1

    response_outputs = response.get("outputs") if isinstance(response.get("outputs"), dict) else {}
    for key, title in {
        "resume_bullets": "AI portfolio resume bullets",
        "linkedin_section": "AI portfolio LinkedIn section",
        "star_stories": "AI portfolio STAR stories",
        "interview_prep": "AI portfolio interview prep",
        "portfolio_descriptions": "AI portfolio descriptions",
    }.items():
        content = response_outputs.get(key)
        if not content:
            continue
        sanitized = _sanitize_content(content, allowed_ids, evidence_by_id)
        evidence_ids = _collect_evidence_ids(sanitized, allowed_ids)
        if not evidence_ids or not _claim_supported(claim_text_from_value(sanitized), evidence_ids, evidence_by_id):
            rejected += 1
            continue
        outputs.append(
            {
                "type": f"agent_portfolio_{key}",
                "title": title,
                "content": sanitized,
                "evidence_ids": evidence_ids,
            }
        )
        accepted += 1

    return outputs, accepted, rejected


def _synthesis_content(response: dict, allowed_ids: set[str], evidence_by_id: dict[str, dict]) -> dict:
    content = {
        "summary": str(response.get("summary") or "")[:4000],
        "positioning": str(response.get("positioning") or "")[:2000],
        "themes": _sanitize_content(response.get("themes") or [], allowed_ids, evidence_by_id),
        "evidence_ids": _valid_evidence_ids(response.get("evidence_ids"), allowed_ids),
    }
    if not content["evidence_ids"]:
        theme_ids = _collect_evidence_ids(content["themes"], allowed_ids)
        content["evidence_ids"] = theme_ids
    return content


def _sanitize_content(value, allowed_ids: set[str], evidence_by_id: dict[str, dict]):
    if isinstance(value, dict):
        clean = {}
        for key, nested in value.items():
            if key in {"evidence_ids", "evidence_local_ids"}:
                clean["evidence_ids"] = _valid_evidence_ids(nested, allowed_ids)
            else:
                clean[key] = _sanitize_content(nested, allowed_ids, evidence_by_id)
        if "evidence_ids" in clean and not _claim_supported(
            claim_text_from_value(clean),
            clean["evidence_ids"],
            evidence_by_id,
        ):
            clean["evidence_ids"] = []
        return clean
    if isinstance(value, list):
        items = []
        for item in value:
            clean = _sanitize_content(item, allowed_ids, evidence_by_id)
            if isinstance(clean, dict) and "evidence_ids" in clean and not clean["evidence_ids"]:
                continue
            items.append(clean)
        return items
    return value


def _collect_evidence_ids(value, allowed_ids: set[str]) -> list[str]:
    ids: list[str] = []

    def walk(nested) -> None:
        if isinstance(nested, dict):
            for key, item in nested.items():
                if key == "evidence_ids":
                    ids.extend(_valid_evidence_ids(item, allowed_ids))
                else:
                    walk(item)
        elif isinstance(nested, list):
            for item in nested:
                walk(item)

    walk(value)
    return _dedupe(ids)


def _allowed_ids(
    projects: list[dict],
    skills: list[dict],
    timeline: list[dict],
    evidence: list[dict],
) -> list[str]:
    return _dedupe(
        [
            *[item.get("id") for item in evidence],
            *[evidence_id for project in projects for evidence_id in project.get("evidence_ids", [])],
            *[
                evidence_id
                for project in projects
                for achievement in project.get("achievements", [])
                for evidence_id in achievement.get("evidence_ids", [])
            ],
            *[evidence_id for skill in skills for evidence_id in skill.get("evidence_ids", [])],
            *[evidence_id for event in timeline for evidence_id in event.get("evidence_ids", [])],
        ]
    )


def _evidence_by_id(evidence: list[dict]) -> dict[str, dict]:
    return {str(item["id"]): item for item in evidence if item.get("id")}


def _claim_supported(claim: str, evidence_ids: list[str], evidence_by_id: dict[str, dict]) -> bool:
    evidence = [evidence_by_id[evidence_id] for evidence_id in evidence_ids if evidence_id in evidence_by_id]
    if not evidence:
        return False
    evidence_texts = [
        " ".join(
            str(item.get(key) or "")
            for key in ("kind", "title", "summary", "file_path", "commit_sha", "snippet")
        )
        for item in evidence
    ]
    evidence_terms = [term for item in evidence for term in item.get("memory_terms", [])]
    return claim_supported_by_evidence(claim, evidence_texts, evidence_terms)


def _valid_evidence_ids(values, allowed_ids: set[str]) -> list[str]:
    if not isinstance(values, list):
        return []
    return _dedupe(str(value) for value in values if str(value) in allowed_ids)


def _trace(
    *,
    status: str,
    provider_name: str,
    started_at: str,
    duration_ms: int,
    accepted: int,
    rejected: int,
    evidence_count: int,
    summary: str | None = None,
    error: str | None = None,
) -> dict:
    return {
        "type": "agent",
        "agent": "career_synthesis_agent",
        "label": "Career Synthesis Agent",
        "tier": "heavy",
        "status": status,
        "provider": provider_name,
        "started_at": started_at,
        "finished_at": _now_iso(),
        "duration_ms": duration_ms,
        "input_evidence_count": evidence_count,
        "input_file_count": 0,
        "accepted": {"outputs": accepted},
        "rejected": {"outputs": rejected},
        "summary": str(summary)[:500] if summary else None,
        "error": str(error)[:1000] if error else None,
    }


def _schema() -> dict:
    return {
        "return": {
            "summary": "cross-repository career memory summary",
            "positioning": "career positioning statement",
            "themes": [
                {
                    "title": "theme",
                    "summary": "evidence-backed theme",
                    "evidence_ids": ["database evidence IDs"],
                }
            ],
            "outputs": {
                "resume_bullets": [{"text": "bullet", "evidence_ids": ["database evidence IDs"]}],
                "linkedin_section": {
                    "headline": "headline",
                    "summary": "summary",
                    "evidence_ids": ["database evidence IDs"],
                },
                "star_stories": [
                    {
                        "situation": "situation",
                        "task": "task",
                        "action": "action",
                        "result": "result",
                        "evidence_ids": ["database evidence IDs"],
                    }
                ],
                "interview_prep": {
                    "answer": "answer",
                    "talking_points": ["points"],
                    "evidence_ids": ["database evidence IDs"],
                },
                "portfolio_descriptions": [
                    {
                        "project": "project",
                        "description": "description",
                        "evidence_ids": ["database evidence IDs"],
                    }
                ],
            },
            "evidence_ids": ["database evidence IDs"],
        }
    }


def _dedupe(values) -> list[str]:
    seen = set()
    result = []
    for value in values:
        if value and value not in seen:
            seen.add(value)
            result.append(value)
    return result


def _duration_ms(started: float) -> int:
    return max(0, int((perf_counter() - started) * 1000))


def _now_iso() -> str:
    return datetime.now(UTC).replace(tzinfo=None).isoformat()


def _load_prompt(name: str) -> str:
    return (PROMPT_DIR / name).read_text(encoding="utf-8")
