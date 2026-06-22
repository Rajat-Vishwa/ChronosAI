from __future__ import annotations

import shutil
from datetime import UTC, datetime
from threading import Thread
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
from chronos.analysis.github_metadata import extract_github_repository_evidence
from chronos.analysis.synthesis import run_career_synthesis
from chronos.config import get_settings
from chronos.db import SessionLocal
from chronos.github import repository_fingerprint
from chronos.memory_index import build_evidence_memory_index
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


def resume_interrupted_jobs() -> int:
    db = SessionLocal()
    try:
        job_ids = [
            job.id
            for job in db.query(AnalysisJob)
            .filter(AnalysisJob.status.in_(["queued", "running"]))
            .order_by(AnalysisJob.created_at)
            .all()
        ]
    finally:
        db.close()

    for job_id in job_ids:
        Thread(target=run_analysis_job, args=(job_id,), daemon=True).start()
    return len(job_ids)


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
        timeline_payloads: list[dict] = []
        evidence_payloads: list[dict] = []
        agent_output_payloads: list[dict] = []

        for index, repository in enumerate(repositories):
            base_progress = index / max(len(repositories), 1)
            fingerprint = _repository_fingerprint(repository)
            existing_project = _latest_project(db, job.user_id, repository)
            if _can_reuse_repository_analysis(job, repository, fingerprint, existing_project):
                _update_repository_job_status(
                    db,
                    job,
                    repository,
                    status="reused",
                    fingerprint=fingerprint,
                    message=f"Reused existing analysis for {repository.full_name}",
                )
                if existing_project:
                    project_payload = _project_payload(existing_project)
                    project_payloads.append(project_payload)
                    skill_payloads.extend(_existing_skill_payloads(db, job.user_id, existing_project.id))
                    evidence_payloads.extend(_existing_evidence_payloads(db, repository))
                _update_job(
                    db,
                    job,
                    progress=0.08 + ((index + 1) / max(len(repositories), 1)) * 0.7,
                    message=f"Reused existing analysis for {repository.full_name}",
                )
                continue

            _update_job(
                db,
                job,
                progress=0.08 + base_progress * 0.7,
                message=f"Analyzing {repository.full_name}",
            )
            _update_repository_job_status(
                db,
                job,
                repository,
                status="running",
                fingerprint=fingerprint,
                message=f"Analyzing {repository.full_name}",
            )
            repository.analysis_status = "analyzing"
            repository.last_analysis_error = None
            db.add(repository)
            db.commit()
            try:
                _clear_repository_memory(db, job.user_id, repository)
                result = _analyze_single_repository(db, job, repository)
                _append_agent_job_traces(db, job, repository, result)
                evidence_map = _persist_evidence(db, job, repository, result)
                evidence_payloads.extend(_synthesis_evidence_payloads(result, evidence_map, repository))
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
                    timeline_payloads.append(event_payload)
                    db.add(TimelineEvent(user_id=job.user_id, job_id=job.id, **event_payload))

                for skill_payload in build_skills(result, evidence_map, project.id):
                    db.add(Skill(user_id=job.user_id, **skill_payload))
                    skill_payloads.append(skill_payload)
                db.commit()
                _mark_repository_analyzed(db, job, repository, fingerprint, project.id, len(evidence_map))
            except Exception as exc:
                db.rollback()
                _mark_repository_failed(db, job, repository, fingerprint, exc)
                _update_job(
                    db,
                    job,
                    progress=0.08 + ((index + 1) / max(len(repositories), 1)) * 0.7,
                    message=f"Failed {repository.full_name}; continuing",
                )
                continue

        _update_job(db, job, progress=0.84, message="Synthesizing cross-repository career memory")
        synthesis_outputs, synthesis_trace = run_career_synthesis(
            projects=project_payloads,
            skills=skill_payloads,
            timeline=timeline_payloads,
            evidence=evidence_payloads,
            settings=settings,
        )
        if synthesis_trace:
            _append_job_trace(db, job, synthesis_trace, "Career Synthesis Agent")

        _update_job(db, job, progress=0.9, message="Generating career outputs")
        for output in [
            *build_outputs(project_payloads, skill_payloads),
            *agent_output_payloads,
            *synthesis_outputs,
        ]:
            if output["evidence_ids"]:
                db.add(GeneratedOutput(user_id=job.user_id, **output))
        _update_job(
            db,
            job,
            status="completed",
            progress=1.0,
            message=_completion_message(job),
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
        return _augment_with_github_metadata(
            db,
            repository,
            analyze_metadata_only(repository.full_name, repository.description, repository.language),
            settings.github_metadata_max_items,
        )

    clone_url = _clone_url_for_repository(db, repository)
    args = {}
    if settings.git_clone_depth > 0:
        args["depth"] = settings.git_clone_depth
    try:
        Repo.clone_from(clone_url, repo_path, **args)
        result = analyze_repository(repo_path, repository.full_name, repository.description)
        result = _augment_with_github_metadata(
            db,
            repository,
            result,
            settings.github_metadata_max_items,
        )
        return run_repository_agents(repo_path, result, settings)
    except Exception:
        return _augment_with_github_metadata(
            db,
            repository,
            analyze_metadata_only(repository.full_name, repository.description, repository.language),
            settings.github_metadata_max_items,
        )
    finally:
        if not settings.keep_clones:
            shutil.rmtree(job_dir, ignore_errors=True)


def _augment_with_github_metadata(
    db: Session,
    repository: Repository,
    result,
    max_items: int,
):
    evidence = extract_github_repository_evidence(db, repository, max_items=max_items)
    if not evidence:
        return result
    result.evidence.extend(evidence)
    result.timeline.extend(_github_timeline_events(evidence))
    return result


def _github_timeline_events(evidence) -> list[dict]:
    events = []
    for item in evidence:
        if not item.occurred_at:
            continue
        period = item.occurred_at.strftime("%Y-%m")
        events.append(
            {
                "title": item.title,
                "summary": item.summary,
                "period": period,
                "technologies": [],
                "evidence_local_ids": [item.local_id],
            }
        )
    return events[:30]


def _persist_evidence(db: Session, job: AnalysisJob, repository: Repository, result) -> dict[str, str]:
    evidence_map: dict[str, str] = {}
    for candidate in result.evidence:
        memory_index = build_evidence_memory_index(
            kind=candidate.kind,
            title=candidate.title,
            summary=candidate.summary,
            file_path=candidate.file_path,
            commit_sha=candidate.commit_sha,
            snippet=candidate.snippet,
            metadata=candidate.metadata,
        )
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
            memory_terms=memory_index.terms,
            memory_vector=memory_index.vector,
        )
        db.add(item)
        db.flush()
        evidence_map[candidate.local_id] = item.id
    db.commit()
    return evidence_map


def _synthesis_evidence_payloads(result, evidence_map: dict[str, str], repository: Repository) -> list[dict]:
    payloads = []
    for candidate in result.evidence:
        evidence_id = evidence_map.get(candidate.local_id)
        if not evidence_id:
            continue
        payloads.append(
            {
                "id": evidence_id,
                "repository": repository.full_name,
                "kind": candidate.kind,
                "title": candidate.title,
                "summary": candidate.summary,
                "file_path": candidate.file_path,
                "commit_sha": candidate.commit_sha,
                "url": _evidence_url(repository, candidate),
                "snippet": (candidate.snippet or "")[:1200],
                "occurred_at": candidate.occurred_at.isoformat() if candidate.occurred_at else None,
                "memory_terms": build_evidence_memory_index(
                    kind=candidate.kind,
                    title=candidate.title,
                    summary=candidate.summary,
                    file_path=candidate.file_path,
                    commit_sha=candidate.commit_sha,
                    snippet=candidate.snippet,
                    metadata=candidate.metadata,
                ).terms[:25],
            }
        )
    return payloads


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
        rewritten_content, evidence_ids = _rewrite_agent_output_evidence(content, evidence_map)
        if not evidence_ids:
            continue
        generated.append(
            {
                "type": f"agent_{output_type}",
                "title": f"{title}: {repository_name}",
                "content": rewritten_content,
                "evidence_ids": evidence_ids,
            }
        )
    return generated


def _append_agent_job_traces(db: Session, job: AnalysisJob, repository: Repository, result) -> None:
    if not getattr(result, "agent_traces", None):
        return

    trace = list(job.trace or [])
    for agent_trace in result.agent_traces:
        trace.append(
            {
                "at": agent_trace.get("finished_at") or _now().isoformat(),
                "status": job.status,
                "progress": job.progress,
                "message": _agent_trace_message(repository, agent_trace),
                "repository": repository.full_name,
                **agent_trace,
            }
        )
    job.trace = trace[-200:]
    job.updated_at = _now()
    db.add(job)
    db.commit()


def _append_job_trace(db: Session, job: AnalysisJob, trace_item: dict, default_label: str) -> None:
    accepted = trace_item.get("accepted", {})
    rejected = trace_item.get("rejected", {})
    accepted_total = sum(int(value or 0) for value in accepted.values())
    rejected_total = sum(int(value or 0) for value in rejected.values())
    suffix = f"{accepted_total} accepted"
    if rejected_total:
        suffix += f", {rejected_total} rejected"
    trace = list(job.trace or [])
    trace.append(
        {
            "at": trace_item.get("finished_at") or _now().isoformat(),
            "status": job.status,
            "progress": job.progress,
            "message": f"{trace_item.get('label') or default_label} {trace_item.get('status', 'completed')}: {suffix}",
            **trace_item,
        }
    )
    job.trace = trace[-200:]
    job.updated_at = _now()
    db.add(job)
    db.commit()


def _agent_trace_message(repository: Repository, agent_trace: dict) -> str:
    label = agent_trace.get("label") or agent_trace.get("agent") or "Agent"
    status = agent_trace.get("status", "completed")
    accepted = agent_trace.get("accepted", {})
    accepted_total = sum(int(value or 0) for value in accepted.values())
    rejected = agent_trace.get("rejected", {})
    rejected_total = sum(int(value or 0) for value in rejected.values())
    suffix = f"{accepted_total} accepted"
    if rejected_total:
        suffix += f", {rejected_total} rejected"
    return f"{label} {status} for {repository.full_name}: {suffix}"


def _rewrite_agent_output_evidence(content, evidence_map: dict[str, str]) -> tuple[object, list[str]]:
    mapped_ids: list[str] = []

    def walk(value):
        if isinstance(value, dict):
            rewritten = {}
            for key, nested in value.items():
                if key in {"evidence_local_ids", "evidence_ids"} and isinstance(nested, list):
                    ids = _map_local_evidence_ids(nested, evidence_map)
                    rewritten["evidence_ids"] = ids
                    for evidence_id in ids:
                        if evidence_id not in mapped_ids:
                            mapped_ids.append(evidence_id)
                else:
                    rewritten[key] = walk(nested)
            return rewritten
        elif isinstance(value, list):
            return [walk(item) for item in value]
        return value

    return walk(content), mapped_ids


def _map_local_evidence_ids(local_ids: list, evidence_map: dict[str, str]) -> list[str]:
    mapped = []
    for local_id in local_ids:
        evidence_id = evidence_map.get(str(local_id))
        if evidence_id and evidence_id not in mapped:
            mapped.append(evidence_id)
    return mapped


def _clear_repository_memory(db: Session, user_id: int, repository: Repository) -> None:
    evidence_ids = [
        item.id
        for item in db.query(EvidenceItem.id)
        .filter(EvidenceItem.user_id == user_id, EvidenceItem.repository_id == repository.id)
        .all()
    ]
    project_ids = [
        item.id
        for item in db.query(ProjectSummary.id)
        .filter(ProjectSummary.user_id == user_id, ProjectSummary.repository_id == repository.id)
        .all()
    ]
    if evidence_ids:
        for model in (GeneratedOutput, TimelineEvent, Skill):
            for item in db.query(model).filter(model.user_id == user_id).all():
                if _overlaps(item.evidence_ids or [], evidence_ids):
                    db.delete(item)
    if project_ids:
        for skill in db.query(Skill).filter(Skill.user_id == user_id).all():
            if _overlaps(skill.project_ids or [], project_ids):
                db.delete(skill)
        (
            db.query(ProjectSummary)
            .filter(ProjectSummary.user_id == user_id, ProjectSummary.repository_id == repository.id)
            .delete(synchronize_session=False)
        )
    (
        db.query(EvidenceItem)
        .filter(EvidenceItem.user_id == user_id, EvidenceItem.repository_id == repository.id)
        .delete(synchronize_session=False)
    )
    db.commit()


def _overlaps(left: list, right: list) -> bool:
    right_set = {str(value) for value in right}
    return any(str(value) in right_set for value in left)


def _repository_fingerprint(repository: Repository) -> str:
    return repository_fingerprint(
        repository.github_id,
        repository.full_name,
        repository.default_branch,
        repository.pushed_at,
    )


def _can_reuse_repository_analysis(
    job: AnalysisJob,
    repository: Repository,
    fingerprint: str,
    existing_project: ProjectSummary | None,
) -> bool:
    if not existing_project:
        return False
    state = (job.repository_status or {}).get(str(repository.id), {})
    if state.get("status") == "completed" and state.get("fingerprint") == fingerprint:
        return True
    if existing_project.job_id == job.id and state.get("fingerprint") == fingerprint:
        return True
    return repository.analysis_status == "analyzed" and repository.analysis_fingerprint == fingerprint


def _latest_project(db: Session, user_id: int, repository: Repository) -> ProjectSummary | None:
    return (
        db.query(ProjectSummary)
        .filter(ProjectSummary.user_id == user_id, ProjectSummary.repository_id == repository.id)
        .order_by(ProjectSummary.created_at.desc())
        .first()
    )


def _project_payload(project: ProjectSummary) -> dict:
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


def _existing_skill_payloads(db: Session, user_id: int, project_id: str) -> list[dict]:
    payloads = []
    for skill in db.query(Skill).filter(Skill.user_id == user_id).all():
        if project_id not in (skill.project_ids or []):
            continue
        payloads.append(
            {
                "name": skill.name,
                "category": skill.category,
                "level": skill.level,
                "confidence": skill.confidence,
                "evidence_ids": skill.evidence_ids,
                "project_ids": skill.project_ids,
            }
        )
    return payloads


def _existing_evidence_payloads(db: Session, repository: Repository) -> list[dict]:
    items = (
        db.query(EvidenceItem)
        .filter(EvidenceItem.repository_id == repository.id)
        .order_by(EvidenceItem.occurred_at.desc().nullslast(), EvidenceItem.created_at.desc())
        .limit(80)
        .all()
    )
    return [
        {
            "id": item.id,
            "repository": repository.full_name,
            "kind": item.kind,
            "title": item.title,
            "summary": item.summary,
            "file_path": item.file_path,
            "commit_sha": item.commit_sha,
            "url": item.url,
            "snippet": (item.snippet or "")[:1200],
            "occurred_at": item.occurred_at.isoformat() if item.occurred_at else None,
            "memory_terms": (item.memory_terms or [])[:25],
        }
        for item in items
    ]


def _update_repository_job_status(
    db: Session,
    job: AnalysisJob,
    repository: Repository,
    *,
    status: str,
    fingerprint: str,
    message: str,
    project_id: str | None = None,
    evidence_count: int | None = None,
    error: str | None = None,
) -> None:
    status_map = dict(job.repository_status or {})
    previous = status_map.get(str(repository.id), {})
    status_map[str(repository.id)] = {
        **previous,
        "repository_id": repository.id,
        "full_name": repository.full_name,
        "status": status,
        "fingerprint": fingerprint,
        "project_id": project_id or previous.get("project_id"),
        "evidence_count": evidence_count if evidence_count is not None else previous.get("evidence_count"),
        "error": error,
        "updated_at": _now().isoformat(),
    }
    job.repository_status = status_map
    job.updated_at = _now()
    db.add(job)
    db.commit()
    _append_job_trace(
        db,
        job,
        {
            "type": "repository",
            "status": status,
            "label": repository.full_name,
            "accepted": {"repositories": 1 if status in {"completed", "reused"} else 0},
            "rejected": {"repositories": 1 if status == "failed" else 0},
            "finished_at": _now().isoformat(),
            "summary": message,
        },
        repository.full_name,
    )


def _mark_repository_analyzed(
    db: Session,
    job: AnalysisJob,
    repository: Repository,
    fingerprint: str,
    project_id: str,
    evidence_count: int,
) -> None:
    repository.analysis_status = "analyzed"
    repository.analysis_fingerprint = fingerprint
    repository.last_analyzed_at = _now()
    repository.last_analysis_job_id = job.id
    repository.last_analysis_error = None
    db.add(repository)
    db.commit()
    _update_repository_job_status(
        db,
        job,
        repository,
        status="completed",
        fingerprint=fingerprint,
        message=f"Completed analysis for {repository.full_name}",
        project_id=project_id,
        evidence_count=evidence_count,
    )


def _mark_repository_failed(
    db: Session,
    job: AnalysisJob,
    repository: Repository,
    fingerprint: str,
    exc: Exception,
) -> None:
    error = str(exc)[:1000]
    repository.analysis_status = "failed"
    repository.last_analysis_error = error
    repository.last_analysis_job_id = job.id
    db.add(repository)
    db.commit()
    _update_repository_job_status(
        db,
        job,
        repository,
        status="failed",
        fingerprint=fingerprint,
        message=f"Failed analysis for {repository.full_name}: {error}",
        error=error,
    )


def _completion_message(job: AnalysisJob) -> str:
    failed = sum(
        1
        for item in (job.repository_status or {}).values()
        if isinstance(item, dict) and item.get("status") == "failed"
    )
    if failed:
        return f"Analysis complete with {failed} failed repos"
    return "Analysis complete"


def _clone_url_for_repository(db: Session, repository: Repository) -> str | None:
    if not repository.clone_url:
        return None
    if not repository.private:
        return repository.clone_url

    account = None
    if repository.github_account_id:
        account = db.get(GitHubAccount, repository.github_account_id)
    if not account:
        account = db.query(GitHubAccount).filter(GitHubAccount.user_id == repository.user_id).first()
    if not account or not account.access_token:
        return repository.clone_url

    token = quote(account.access_token, safe="")
    return repository.clone_url.replace("https://", f"https://x-access-token:{token}@")


def _evidence_url(repository: Repository, candidate) -> str | None:
    metadata_url = candidate.metadata.get("html_url") if getattr(candidate, "metadata", None) else None
    if metadata_url:
        return metadata_url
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
