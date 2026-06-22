from __future__ import annotations

from datetime import datetime

from chronos.analysis.analyzer import AnalysisResult


def build_project_summary(result: AnalysisResult, evidence_id_map: dict[str, str]) -> dict:
    evidence_ids = _map_ids([item.local_id for item in result.evidence[:10]], evidence_id_map)
    achievements = []
    for feature in result.features[:6]:
        mapped = _map_ids(feature.evidence_local_ids, evidence_id_map)
        if not mapped:
            continue
        achievements.append(
            {
                "title": feature.title,
                "summary": feature.summary,
                "category": feature.category,
                "technologies": feature.technologies,
                "evidence_ids": mapped,
            }
        )
    return {
        "title": result.repository_name,
        "description": result.purpose,
        "architecture": result.architecture,
        "contribution": result.contribution,
        "tech_stack": result.tech_stack,
        "achievements": achievements,
        "evidence_ids": evidence_ids,
    }


def build_timeline_events(result: AnalysisResult, evidence_id_map: dict[str, str]) -> list[dict]:
    events: list[dict] = []
    for item in result.timeline:
        mapped = _map_ids(item.get("evidence_local_ids", []), evidence_id_map)
        if not mapped:
            continue
        period_start = _parse_period(item.get("period"))
        events.append(
            {
                "title": item["title"],
                "summary": item["summary"],
                "period_start": period_start,
                "period_end": period_start,
                "technologies": item.get("technologies", []),
                "evidence_ids": mapped,
            }
        )
    return events


def build_skills(result: AnalysisResult, evidence_id_map: dict[str, str], project_id: str | None) -> list[dict]:
    skills: list[dict] = []
    for skill in result.skills:
        mapped = _map_ids(skill.get("evidence_local_ids", []), evidence_id_map)
        if not mapped:
            continue
        skills.append(
            {
                "name": skill["name"],
                "category": skill["category"],
                "level": skill["level"],
                "confidence": skill["confidence"],
                "evidence_ids": mapped,
                "project_ids": [project_id] if project_id else [],
            }
        )
    return skills


def build_outputs(projects: list[dict], skills: list[dict]) -> list[dict]:
    evidence_pool = _dedupe(
        evidence_id
        for project in projects
        for evidence_id in project.get("evidence_ids", [])[:3]
    )
    resume_bullets = []
    for project in projects:
        for achievement in project.get("achievements", [])[:3]:
            evidence_ids = achievement.get("evidence_ids", [])
            if not evidence_ids:
                continue
            techs = ", ".join(achievement.get("technologies", [])[:3])
            detail = f" using {techs}" if techs else ""
            resume_bullets.append(
                {
                    "text": f"{achievement['summary'].rstrip('.')}{detail} in {project['title']}.",
                    "evidence_ids": evidence_ids,
                }
            )

    top_skills = ", ".join(skill["name"] for skill in skills[:8])
    linkedin = {
        "headline": "Software engineer with evidence-backed experience across code, architecture, and delivery",
        "summary": (
            "Built and evolved production-style software systems across "
            f"{top_skills or 'multiple technologies'}, with Chronos evidence linked to repositories, "
            "files, and commit history."
        ),
        "evidence_ids": evidence_pool,
    }
    star_stories = []
    for project in projects[:4]:
        achievement = next((item for item in project.get("achievements", []) if item.get("evidence_ids")), None)
        if not achievement:
            continue
        star_stories.append(
            {
                "situation": f"{project['title']} needed reliable implementation around {achievement['category'].lower()} work.",
                "task": "Understand the codebase, identify ownership evidence, and deliver maintainable functionality.",
                "action": achievement["summary"],
                "result": "Created reusable career evidence that can be traced back to concrete repository artifacts.",
                "evidence_ids": achievement["evidence_ids"],
            }
        )

    portfolio = [
        {
            "project": project["title"],
            "description": project["description"],
            "architecture": project["architecture"],
            "tech_stack": project["tech_stack"],
            "evidence_ids": project["evidence_ids"],
        }
        for project in projects
        if project.get("evidence_ids")
    ]

    interview = {
        "answer": (
            "A strong interview narrative is to explain how you used repository evidence to move from "
            "vague commit history to concrete features, architecture, testing, and delivery outcomes."
        ),
        "talking_points": [bullet["text"] for bullet in resume_bullets[:5]],
        "evidence_ids": evidence_pool,
    }

    return [
        {
            "type": "resume_bullets",
            "title": "Evidence-backed resume bullets",
            "content": resume_bullets,
            "evidence_ids": _dedupe(e for bullet in resume_bullets for e in bullet["evidence_ids"]),
        },
        {
            "type": "linkedin_section",
            "title": "LinkedIn experience section",
            "content": linkedin,
            "evidence_ids": linkedin["evidence_ids"],
        },
        {
            "type": "star_stories",
            "title": "STAR interview stories",
            "content": star_stories,
            "evidence_ids": _dedupe(e for story in star_stories for e in story["evidence_ids"]),
        },
        {
            "type": "interview_prep",
            "title": "Interview prep answer",
            "content": interview,
            "evidence_ids": interview["evidence_ids"],
        },
        {
            "type": "portfolio_descriptions",
            "title": "Portfolio project descriptions",
            "content": portfolio,
            "evidence_ids": _dedupe(e for item in portfolio for e in item["evidence_ids"]),
        },
    ]


def _map_ids(local_ids: list[str], evidence_id_map: dict[str, str]) -> list[str]:
    return _dedupe(evidence_id_map[local_id] for local_id in local_ids if local_id in evidence_id_map)


def _dedupe(values) -> list[str]:
    seen = set()
    result = []
    for value in values:
        if value and value not in seen:
            seen.add(value)
            result.append(value)
    return result


def _parse_period(period: str | None) -> datetime | None:
    if not period:
        return None
    try:
        return datetime.strptime(period, "%Y-%m")
    except ValueError:
        return None

