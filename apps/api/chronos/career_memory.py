from __future__ import annotations

from pathlib import Path

from sqlalchemy.orm import Session

from chronos.analysis.llm import AgentLLMProvider, get_agent_llm_provider
from chronos.config import Settings
from chronos.evidence_guard import claim_supported_by_evidence, claim_text_from_value
from chronos.memory_index import ensure_evidence_memory_index, rank_evidence
from chronos.models import EvidenceItem, ProjectSummary, Skill, TimelineEvent, User


PROMPT_DIR = Path(__file__).parent / "analysis" / "prompts"
SUPPORTED_OUTPUT_TYPES = {
    "resume_bullets",
    "linkedin_section",
    "star_stories",
    "interview_prep",
    "portfolio_descriptions",
}


def answer_career_question(
    db: Session,
    user: User,
    question: str,
    settings: Settings,
    provider: AgentLLMProvider | None = None,
) -> tuple[str, list[str]]:
    payload = build_memory_payload(db, user, question=query_for_question(question), evidence_limit=24)
    allowed_ids = set(payload["rules"]["allowed_evidence_ids"])
    if not allowed_ids:
        return "I do not have enough evidence yet. Run repository analysis first.", []

    provider = provider or get_agent_llm_provider(settings)
    response = provider.generate_json(_load_prompt("career_chat_agent.md"), payload, "heavy")
    evidence_ids = _valid_evidence_ids(response.get("evidence_ids"), allowed_ids)
    answer = str(response.get("answer") or "").strip()
    if not answer or not evidence_ids or not _payload_claim_supported(answer, evidence_ids, payload):
        return _fallback_chat_answer(question, payload), payload["rules"]["allowed_evidence_ids"][:5]
    return answer[:8000], evidence_ids


def generate_career_output(
    db: Session,
    user: User,
    output_type: str,
    settings: Settings,
    provider: AgentLLMProvider | None = None,
) -> dict:
    if output_type not in SUPPORTED_OUTPUT_TYPES:
        allowed = ", ".join(sorted(SUPPORTED_OUTPUT_TYPES))
        raise ValueError(f"Unsupported output type '{output_type}'. Choose one of: {allowed}")

    payload = build_memory_payload(db, user, question=output_type.replace("_", " "), evidence_limit=36)
    payload["agent"] = {"name": "career_output_agent", "tier": "heavy"}
    payload["requested_output_type"] = output_type
    payload["schema"] = _output_schema(output_type)
    allowed_ids = set(payload["rules"]["allowed_evidence_ids"])
    if not allowed_ids:
        raise ValueError("Run repository analysis before generating outputs")

    provider = provider or get_agent_llm_provider(settings)
    response = provider.generate_json(_load_prompt("career_output_agent.md"), payload, "heavy")
    generated = _validated_output(output_type, response, allowed_ids, payload)
    if generated:
        return generated
    return _fallback_output(output_type, payload)


def build_memory_payload(db: Session, user: User, question: str, evidence_limit: int = 24) -> dict:
    all_evidence = _evidence(db, user)
    ensure_evidence_memory_index(db, all_evidence)
    evidence = rank_evidence(all_evidence, question, evidence_limit)
    projects = [_serialize_project(project) for project in _projects(db, user)]
    skills = [_serialize_skill(skill) for skill in _skills(db, user)]
    timeline = [_serialize_timeline_event(event) for event in _timeline(db, user)]
    evidence_ids = _dedupe(
        [
            *[item.id for item in evidence],
            *[evidence_id for project in projects for evidence_id in project["evidence_ids"]],
            *[evidence_id for skill in skills for evidence_id in skill["evidence_ids"]],
            *[evidence_id for event in timeline for evidence_id in event["evidence_ids"]],
        ]
    )
    return {
        "agent": {"name": "career_chat_agent", "tier": "heavy"},
        "question": question,
        "projects": projects,
        "skills": skills,
        "timeline": timeline,
        "evidence": [_serialize_evidence(item) for item in evidence],
        "rules": {
            "evidence_required": True,
            "allowed_evidence_ids": evidence_ids,
            "return_json_only": True,
        },
    }


def query_for_question(question: str) -> str:
    return question.strip() or "career memory"

def _validated_output(output_type: str, response: dict, allowed_ids: set[str], payload: dict) -> dict | None:
    evidence_ids = _valid_evidence_ids(response.get("evidence_ids"), allowed_ids)
    evidence_by_id = _payload_evidence_by_id(payload)
    content = _sanitize_content(response.get("content"), allowed_ids, evidence_by_id)
    content_evidence_ids = _collect_evidence_ids(content, allowed_ids)
    evidence_ids = _dedupe([*evidence_ids, *content_evidence_ids])
    title = str(response.get("title") or f"Generated {output_type.replace('_', ' ')}")[:500]
    if (
        not evidence_ids
        or content in ({}, [], None)
        or not _payload_claim_supported(claim_text_from_value({"title": title, "content": content}), evidence_ids, payload)
    ):
        return None
    return {
        "type": output_type,
        "title": title,
        "content": content,
        "evidence_ids": evidence_ids,
    }


def _sanitize_content(value, allowed_ids: set[str], evidence_by_id: dict[str, dict] | None = None):
    if isinstance(value, dict):
        clean = {}
        for key, nested in value.items():
            if key in {"evidence_ids", "evidence_local_ids"}:
                clean["evidence_ids"] = _valid_evidence_ids(nested, allowed_ids)
            else:
                clean[key] = _sanitize_content(nested, allowed_ids, evidence_by_id)
        if "evidence_ids" in clean and evidence_by_id:
            if not _serialized_claim_supported(claim_text_from_value(clean), clean["evidence_ids"], evidence_by_id):
                clean["evidence_ids"] = []
        return clean
    if isinstance(value, list):
        clean_items = []
        for item in value:
            clean = _sanitize_content(item, allowed_ids, evidence_by_id)
            if isinstance(clean, dict) and "evidence_ids" in clean and not clean["evidence_ids"]:
                continue
            clean_items.append(clean)
        return clean_items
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


def _payload_claim_supported(claim: str, evidence_ids: list[str], payload: dict) -> bool:
    return _serialized_claim_supported(claim, evidence_ids, _payload_evidence_by_id(payload))


def _serialized_claim_supported(claim: str, evidence_ids: list[str], evidence_by_id: dict[str, dict]) -> bool:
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


def _payload_evidence_by_id(payload: dict) -> dict[str, dict]:
    return {str(item["id"]): item for item in payload.get("evidence", []) if isinstance(item, dict) and item.get("id")}


def _fallback_chat_answer(question: str, payload: dict) -> str:
    evidence = payload["evidence"][:5]
    if not evidence:
        return "I do not have enough evidence yet. Run repository analysis first."
    lines = [
        f"I can answer '{question}' from stored Chronos evidence, but the model response did not include valid citations.",
        "The strongest available evidence is:",
    ]
    for item in evidence:
        lines.append(f"- {item['id']}: {item['title']}")
    return "\n".join(lines)


def _fallback_output(output_type: str, payload: dict) -> dict:
    evidence_ids = payload["rules"]["allowed_evidence_ids"][:5]
    projects = payload["projects"]
    skills = payload["skills"]
    title = f"Evidence-backed {output_type.replace('_', ' ')}"
    if output_type == "resume_bullets":
        content = _fallback_resume_bullets(projects, evidence_ids)
    elif output_type == "linkedin_section":
        skill_names = ", ".join(skill["name"] for skill in skills[:8]) or "software engineering"
        content = {
            "headline": "Software engineer with evidence-backed project delivery",
            "summary": f"Built and evolved repository-backed software across {skill_names}.",
            "evidence_ids": evidence_ids,
        }
    elif output_type == "star_stories":
        content = _fallback_star_stories(projects, evidence_ids)
    elif output_type == "interview_prep":
        content = {
            "answer": "A strong answer is to walk through the project evidence, explain the engineering problem, and cite the code, tests, or architecture artifacts that prove the work.",
            "talking_points": [project["title"] for project in projects[:5]],
            "evidence_ids": evidence_ids,
        }
    else:
        content = [
            {
                "project": project["title"],
                "description": project["description"],
                "evidence_ids": project["evidence_ids"][:5] or evidence_ids,
            }
            for project in projects[:5]
        ]
    content_evidence_ids = _collect_evidence_ids(content, set(payload["rules"]["allowed_evidence_ids"])) or evidence_ids
    return {"type": output_type, "title": title, "content": content, "evidence_ids": content_evidence_ids}


def _fallback_resume_bullets(projects: list[dict], evidence_ids: list[str]) -> list[dict]:
    bullets = []
    for project in projects[:5]:
        achievement = next((item for item in project["achievements"] if item.get("evidence_ids")), None)
        ids = (achievement or {}).get("evidence_ids", [])[:5] or project["evidence_ids"][:5] or evidence_ids
        text = (achievement or {}).get("summary") or project["description"]
        bullets.append({"text": f"{text.rstrip('.')} in {project['title']}.", "evidence_ids": ids})
    return bullets or [{"text": "Built repository-backed software with traceable evidence.", "evidence_ids": evidence_ids}]


def _fallback_star_stories(projects: list[dict], evidence_ids: list[str]) -> list[dict]:
    stories = []
    for project in projects[:3]:
        ids = project["evidence_ids"][:5] or evidence_ids
        stories.append(
            {
                "situation": f"{project['title']} needed maintainable engineering work.",
                "task": "Use the repository evidence to explain what was built and why it mattered technically.",
                "action": project["contribution"],
                "result": "Created a traceable career story linked back to concrete repository artifacts.",
                "evidence_ids": ids,
            }
        )
    return stories


def _output_schema(output_type: str) -> dict:
    return {
        "requested_output_type": output_type,
        "return": {
            "title": "short title",
            "content": "JSON artifact matching requested_output_type",
            "evidence_ids": ["database evidence IDs from allowed_evidence_ids"],
        },
    }


def _serialize_project(project: ProjectSummary) -> dict:
    return {
        "id": project.id,
        "title": project.title,
        "description": project.description,
        "architecture": project.architecture,
        "contribution": project.contribution,
        "tech_stack": project.tech_stack,
        "achievements": project.achievements,
        "evidence_ids": project.evidence_ids,
    }


def _serialize_skill(skill: Skill) -> dict:
    return {
        "id": skill.id,
        "name": skill.name,
        "category": skill.category,
        "level": skill.level,
        "confidence": skill.confidence,
        "evidence_ids": skill.evidence_ids,
        "project_ids": skill.project_ids,
    }


def _serialize_timeline_event(event: TimelineEvent) -> dict:
    return {
        "id": event.id,
        "title": event.title,
        "summary": event.summary,
        "period_start": event.period_start.isoformat() if event.period_start else None,
        "period_end": event.period_end.isoformat() if event.period_end else None,
        "technologies": event.technologies,
        "evidence_ids": event.evidence_ids,
    }


def _serialize_evidence(item: EvidenceItem) -> dict:
    return {
        "id": item.id,
        "kind": item.kind,
        "title": item.title,
        "summary": item.summary,
        "file_path": item.file_path,
        "commit_sha": item.commit_sha,
        "url": item.url,
        "snippet": (item.snippet or "")[:1800],
        "occurred_at": item.occurred_at.isoformat() if item.occurred_at else None,
        "memory_terms": (item.memory_terms or [])[:25],
    }


def _projects(db: Session, user: User) -> list[ProjectSummary]:
    return (
        db.query(ProjectSummary)
        .filter(ProjectSummary.user_id == user.id)
        .order_by(ProjectSummary.created_at.desc())
        .all()
    )


def _skills(db: Session, user: User) -> list[Skill]:
    return (
        db.query(Skill)
        .filter(Skill.user_id == user.id)
        .order_by(Skill.confidence.desc(), Skill.name.asc())
        .all()
    )


def _timeline(db: Session, user: User) -> list[TimelineEvent]:
    return (
        db.query(TimelineEvent)
        .filter(TimelineEvent.user_id == user.id)
        .order_by(TimelineEvent.period_start.desc().nullslast(), TimelineEvent.created_at.desc())
        .all()
    )


def _evidence(db: Session, user: User) -> list[EvidenceItem]:
    return (
        db.query(EvidenceItem)
        .filter(EvidenceItem.user_id == user.id)
        .order_by(EvidenceItem.occurred_at.desc().nullslast(), EvidenceItem.created_at.desc())
        .all()
    )


def _valid_evidence_ids(values, allowed_ids: set[str]) -> list[str]:
    if not isinstance(values, list):
        return []
    return _dedupe(str(value) for value in values if str(value) in allowed_ids)


def _dedupe(values) -> list[str]:
    seen = set()
    result = []
    for value in values:
        if value and value not in seen:
            seen.add(value)
            result.append(value)
    return result

def _load_prompt(name: str) -> str:
    return (PROMPT_DIR / name).read_text(encoding="utf-8")
