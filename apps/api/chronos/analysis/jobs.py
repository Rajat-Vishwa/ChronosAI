from __future__ import annotations

import shutil
from datetime import UTC, datetime
from pathlib import Path
from urllib.parse import quote

from git import Repo
from sqlalchemy.orm import Session

from chronos.analysis.agent_runner import run_repository_agents
from chronos.analysis.agents import (
    build_outputs,
    build_project_summary,
    build_skills,
    build_timeline_events,
)
from chronos.analysis.analyzer import analyze_metadata_only, analyze_repository
from chronos.config import get_settings
from chronos.db import SessionLocal
from chronos.models import (
    AnalysisJob,
    EvidenceItem,
    GeneratedOutput,
    GitHubAccount,
    ProjectSummary,
    Repository,
    Skill,
    TimelineEvent,
)


def run_analysis_job(job_id: str) -> None:
    settings = get_settings()
    db = SessionLocal()
    job = db.get(AnalysisJob, job_id)
    if not job:
        db.close()
        return

    try:
        _update_job(db, job, status="running", progress=0.03, message="Starting analysis", started_at=_now())
        repositories = db.query(Repository).filter(Repository.id.in_(job.repository_ids)).all()
        project_payloads: list[dict] = []
        skill_payloads: list[dict] = []
        agent_output_payloads: list[dict] = []

        for index, repository in enumerate(repositories):
            base_progress = index / max(len(repositories), 1)
            _update_job(
                db,
                job,
                progress=0.08 + base_progress * 0.7,
                message=f"Analyzing {repository.full_name}",
            )
            result = _analyze_single_repository(db, job, repository)
            evidence_map = _persist_evidence(db, job, repository, result)
            agent_output_payloads.extend(_agent_generated_outputs(result, evidence_map, repository.full_name))
            project_payload = build_project_summary(result, evidence_map)
            project = ProjectSummary(
                user_id=job.user_id,
                repository_id=repository.id,
                job_id=job.id,
                **project_payload,
            )
            db.add(project)
            db.flush()
            project_payload["id"] = project.id
            project_payloads.append(project_payload)

            for event_payload in build_timeline_events(result, evidence_map):
                db.add(TimelineEvent(user_id=job.user_id, job_id=job.id, **event_payload))

            for skill_payload in build_skills(result, evidence_map, project.id):
                db.add(Skill(user_id=job.user_id, **skill_payload))
                skill_payloads.append(skill_payload)
            db.commit()

        _update_job(db, job, progress=0.86, message="Generating career outputs")
        for output in [*build_outputs(project_payloads, skill_payloads), *agent_output_payloads]:
            if output["evidence_ids"]:
                db.add(GeneratedOutput(user_id=job.user_id, **output))
        _update_job(
            db,
            job,
            status="completed",
            progress=1.0,
            message="Analysis complete",
            finished_at=_now(),
        )
        db.commit()
    except Exception as exc:  # pragma: no cover - defensive job boundary
        _update_job(
            db,
            job,
            status="failed",
            progress=1.0,
            message="Analysis failed",
            error=str(exc),
            finished_at=_now(),
        )
        db.commit()
    finally:
        db.close()


def _analyze_single_repository(db: Session, job: AnalysisJob, repository: Repository):
    settings = get_settings()
    job_dir = settings.analysis_root / job.id / str(repository.id)
    repo_path = job_dir / "repo"
    if job_dir.exists():
        shutil.rmtree(job_dir, ignore_errors=True)
    job_dir.mkdir(parents=True, exist_ok=True)

    if not repository.clone_url:
        return analyze_metadata_only(repository.full_name, repository.description, repository.language)

    clone_url = _clone_url_for_repository(db, repository)
    args = {}
    if settings.git_clone_depth > 0:
        args["depth"] = settings.git_clone_depth
    try:
        Repo.clone_from(clone_url, repo_path, **args)
        result = analyze_repository(repo_path, repository.full_name, repository.description)
        return run_repository_agents(repo_path, result, settings)
    except Exception:
        return analyze_metadata_only(repository.full_name, repository.description, repository.language)
    finally:
        if not settings.keep_clones:
            shutil.rmtree(job_dir, ignore_errors=True)


def _persist_evidence(db: Session, job: AnalysisJob, repository: Repository, result) -> dict[str, str]:
    evidence_map: dict[str, str] = {}
    for candidate in result.evidence:
        item = EvidenceItem(
            user_id=job.user_id,
            repository_id=repository.id,
            job_id=job.id,
            kind=candidate.kind,
            source_id=candidate.source_id,
            title=candidate.title[:500],
            summary=candidate.summary,
            file_path=candidate.file_path,
            commit_sha=candidate.commit_sha,
            url=_evidence_url(repository, candidate),
            snippet=candidate.snippet,
            occurred_at=candidate.occurred_at,
            evidence_metadata=candidate.metadata,
        )
        db.add(item)
        db.flush()
        evidence_map[candidate.local_id] = item.id
    db.commit()
    return evidence_map


def _agent_generated_outputs(result, evidence_map: dict[str, str], repository_name: str) -> list[dict]:
    output_payload = result.agent_outputs.get("output_writer_agent")
    if not isinstance(output_payload, dict):
        return []

    generated = []
    for output_type, title in {
        "resume_bullets": "AI-written resume bullets",
        "linkedin_section": "AI-written LinkedIn section",
        "star_stories": "AI-written STAR stories",
        "interview_prep": "AI-written interview prep",
        "portfolio_descriptions": "AI-written portfolio descriptions",
    }.items():
        content = output_payload.get(output_type)
        if not content:
            continue
        evidence_ids = _map_agent_output_evidence(content, evidence_map)
        if not evidence_ids:
            continue
        generated.append(
            {
                "type": f"agent_{output_type}",
                "title": f"{title}: {repository_name}",
                "content": content,
                "evidence_ids": evidence_ids,
            }
        )
    return generated


def _map_agent_output_evidence(content, evidence_map: dict[str, str]) -> list[str]:
    local_ids: list[str] = []

    def walk(value) -> None:
        if isinstance(value, dict):
            for key, nested in value.items():
                if key in {"evidence_local_ids", "evidence_ids"} and isinstance(nested, list):
                    local_ids.extend(str(item) for item in nested)
                else:
                    walk(nested)
        elif isinstance(value, list):
            for item in value:
                walk(item)

    walk(content)
    mapped = []
    for local_id in local_ids:
        evidence_id = evidence_map.get(local_id)
        if evidence_id and evidence_id not in mapped:
            mapped.append(evidence_id)
    return mapped


def _clone_url_for_repository(db: Session, repository: Repository) -> str | None:
    if not repository.clone_url:
        return None
    if not repository.private:
        return repository.clone_url

    account = db.query(GitHubAccount).filter(GitHubAccount.user_id == repository.user_id).first()
    if not account or not account.access_token:
        return repository.clone_url

    token = quote(account.access_token, safe="")
    return repository.clone_url.replace("https://", f"https://x-access-token:{token}@")


def _evidence_url(repository: Repository, candidate) -> str | None:
    if not repository.html_url:
        return None
    if candidate.commit_sha:
        return f"{repository.html_url}/commit/{candidate.commit_sha}"
    if candidate.file_path and repository.default_branch:
        return f"{repository.html_url}/blob/{repository.default_branch}/{candidate.file_path}"
    return repository.html_url


def _update_job(db: Session, job: AnalysisJob, **values) -> None:
    trace = list(job.trace or [])
    trace.append(
        {
            "at": _now().isoformat(),
            "status": values.get("status", job.status),
            "message": values.get("message", job.message),
            "progress": values.get("progress", job.progress),
        }
    )
    values["trace"] = trace[-100:]
    values["updated_at"] = _now()
    for key, value in values.items():
        setattr(job, key, value)
    db.add(job)
    db.commit()


def _now() -> datetime:
    return datetime.now(UTC).replace(tzinfo=None)


if __name__ == "__main__":
    print("Chronos analysis worker is embedded in FastAPI BackgroundTasks for the MVP.")
