from __future__ import annotations

from contextlib import asynccontextmanager
from uuid import uuid4

from fastapi import BackgroundTasks, Depends, FastAPI, HTTPException, Query, Request, Response
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import RedirectResponse
from sqlalchemy.orm import Session

from chronos.analysis.agent_runner import get_agent_catalog
from chronos.analysis.jobs import resume_interrupted_jobs, run_analysis_job
from chronos.career_memory import answer_career_question, generate_career_output
from chronos.config import Settings, get_settings
from chronos.db import get_db, init_db
from chronos.github import build_login_url, exchange_code_for_token, seed_demo_repositories, sync_github_account, sync_repositories
from chronos.memory_index import ensure_evidence_memory_index
from chronos.models import (
    AnalysisJob,
    ChatMessage,
    EvidenceItem,
    GeneratedOutput,
    GitHubAccount,
    ProjectSummary,
    Repository,
    Skill,
    TimelineEvent,
    User,
)
from chronos.schemas import (
    AnalysisJobCreate,
    AnalysisJobOut,
    AgentCatalogOut,
    CareerProfileOut,
    ChatIn,
    ChatOut,
    GeneratedOutputOut,
    GitHubAccountOut,
    GitHubTokenIn,
    GitHubTokenOut,
    ProjectSummaryOut,
    RepositoryOut,
    RepositorySelectionIn,
    SkillOut,
    TimelineEventOut,
)


settings = get_settings()


@asynccontextmanager
async def lifespan(_: FastAPI):
    init_db()
    resume_interrupted_jobs()
    yield


app = FastAPI(title="Chronos AI API", version="0.1.0", lifespan=lifespan)

app.add_middleware(
    CORSMiddleware,
    allow_origins=[settings.frontend_url, "http://localhost:3000", "http://127.0.0.1:3000"],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)


def get_or_create_user(
    request: Request,
    db: Session = Depends(get_db),
    settings: Settings = Depends(get_settings),
) -> User:
    cookie = request.cookies.get("chronos_user_id")
    if cookie:
        user = db.get(User, int(cookie)) if cookie.isdigit() else None
        if user:
            return user

    account = db.query(GitHubAccount).order_by(GitHubAccount.id).first()
    if account:
        return account.user

    if settings.github_token:
        return sync_github_account(db, settings.github_token, "env:GITHUB_TOKEN")

    user = db.query(User).order_by(User.id).first()
    if not user:
        user = User(name="Demo Engineer", email="demo@chronos.local")
        db.add(user)
        db.commit()
        db.refresh(user)
    seed_demo_repositories(db, user)
    return user


def _user_from_cookie_or_default(request: Request, db: Session) -> User | None:
    cookie = request.cookies.get("chronos_user_id")
    if cookie and cookie.isdigit():
        user = db.get(User, int(cookie))
        if user:
            return user
    return db.query(User).order_by(User.id).first()


@app.get("/health")
def health() -> dict:
    return {"ok": True, "app": settings.app_name}


@app.get("/auth/github/login")
def github_login(
    include_private: bool = Query(default=False),
    settings: Settings = Depends(get_settings),
) -> RedirectResponse:
    state = uuid4().hex
    url = build_login_url(settings, include_private=include_private, state=state)
    response = RedirectResponse(url)
    response.set_cookie("chronos_oauth_state", state, httponly=True, samesite="lax")
    return response


@app.get("/auth/github/callback")
async def github_callback(
    request: Request,
    code: str,
    state: str | None = None,
    db: Session = Depends(get_db),
    settings: Settings = Depends(get_settings),
) -> RedirectResponse:
    expected_state = request.cookies.get("chronos_oauth_state")
    if expected_state and state != expected_state:
        raise HTTPException(status_code=400, detail="Invalid OAuth state")
    token, scopes = await exchange_code_for_token(settings, code)
    user = sync_github_account(db, token, scopes)
    sync_repositories(db, user)
    response = RedirectResponse(f"{settings.frontend_url}?connected=github")
    response.set_cookie("chronos_user_id", str(user.id), httponly=True, samesite="lax")
    response.delete_cookie("chronos_oauth_state")
    return response


@app.post("/auth/github/token", response_model=GitHubTokenOut)
def github_token_connect(
    payload: GitHubTokenIn,
    request: Request,
    response: Response,
    db: Session = Depends(get_db),
) -> dict:
    existing_user = _user_from_cookie_or_default(request, db)
    user = sync_github_account(db, payload.token, "pat", user=existing_user)
    repositories = sync_repositories(db, user)
    response.set_cookie("chronos_user_id", str(user.id), httponly=True, samesite="lax")
    account = (
        db.query(GitHubAccount)
        .filter(GitHubAccount.user_id == user.id)
        .order_by(GitHubAccount.updated_at.desc())
        .first()
    )
    return {
        "user_id": user.id,
        "login": account.login if account else user.name,
        "repository_count": len(repositories),
        "account_count": db.query(GitHubAccount).filter(GitHubAccount.user_id == user.id).count(),
    }


@app.get("/github/accounts", response_model=list[GitHubAccountOut])
def github_accounts(
    db: Session = Depends(get_db),
    user: User = Depends(get_or_create_user),
) -> list[GitHubAccount]:
    return db.query(GitHubAccount).filter(GitHubAccount.user_id == user.id).order_by(GitHubAccount.id).all()


@app.get("/repos", response_model=list[RepositoryOut])
def list_repos(
    db: Session = Depends(get_db),
    user: User = Depends(get_or_create_user),
) -> list:
    return sync_repositories(db, user)


@app.patch("/repos/{repo_id}", response_model=RepositoryOut)
def update_repository_selection(
    repo_id: int,
    payload: RepositorySelectionIn,
    db: Session = Depends(get_db),
    user: User = Depends(get_or_create_user),
) -> Repository:
    repo = db.get(Repository, repo_id)
    if not repo or repo.user_id != user.id:
        raise HTTPException(status_code=404, detail="Repository not found")
    repo.selected = payload.selected
    db.add(repo)
    db.commit()
    db.refresh(repo)
    return repo


@app.post("/analysis/jobs", response_model=AnalysisJobOut)
def create_analysis_job(
    payload: AnalysisJobCreate,
    background_tasks: BackgroundTasks,
    db: Session = Depends(get_db),
    user: User = Depends(get_or_create_user),
) -> AnalysisJob:
    repos = sync_repositories(db, user)
    repo_ids = {repo.id for repo in repos}
    requested = [repo_id for repo_id in payload.repository_ids if repo_id in repo_ids]
    if not requested:
        raise HTTPException(status_code=400, detail="Select at least one repository you can access")
    job = AnalysisJob(user_id=user.id, repository_ids=requested, message="Queued for repository analysis")
    db.add(job)
    db.commit()
    db.refresh(job)
    background_tasks.add_task(run_analysis_job, job.id)
    return job


@app.get("/analysis/jobs", response_model=list[AnalysisJobOut])
def list_analysis_jobs(
    limit: int = Query(default=10, ge=1, le=50),
    db: Session = Depends(get_db),
    user: User = Depends(get_or_create_user),
) -> list[AnalysisJob]:
    return (
        db.query(AnalysisJob)
        .filter(AnalysisJob.user_id == user.id)
        .order_by(AnalysisJob.created_at.desc(), AnalysisJob.id.desc())
        .limit(limit)
        .all()
    )


@app.get("/analysis/jobs/{job_id}", response_model=AnalysisJobOut)
def get_analysis_job(
    job_id: str,
    db: Session = Depends(get_db),
    user: User = Depends(get_or_create_user),
) -> AnalysisJob:
    job = db.get(AnalysisJob, job_id)
    if not job or job.user_id != user.id:
        raise HTTPException(status_code=404, detail="Analysis job not found")
    return job


@app.get("/analysis/agents", response_model=list[AgentCatalogOut])
def analysis_agents() -> list[dict]:
    return get_agent_catalog(include_prompts=True)


@app.get("/career/profile", response_model=CareerProfileOut)
def career_profile(
    db: Session = Depends(get_db),
    user: User = Depends(get_or_create_user),
) -> dict:
    projects = _projects(db, user)
    skills = _skills(db, user)
    timeline = _timeline(db, user)
    evidence = _evidence(db, user)
    ensure_evidence_memory_index(db, evidence)
    outputs = _outputs(db, user)
    scorecard = {
        "years": _estimate_years(timeline),
        "projects": len(projects),
        "skills": len(skills),
        "evidence": len(evidence),
        "advanced_skills": sum(1 for skill in skills if skill.level == "Advanced"),
    }
    return {
        "user": {"id": user.id, "name": user.name, "email": user.email, "avatar_url": user.avatar_url},
        "scorecard": scorecard,
        "projects": projects,
        "skills": skills,
        "timeline": timeline,
        "outputs": [
            {
                "id": item.id,
                "type": item.type,
                "title": item.title,
                "content": item.content,
                "evidence_ids": item.evidence_ids,
                "created_at": item.created_at,
            }
            for item in outputs
        ],
        "evidence": evidence,
    }


@app.get("/career/timeline", response_model=list[TimelineEventOut])
def career_timeline(
    db: Session = Depends(get_db),
    user: User = Depends(get_or_create_user),
) -> list[TimelineEvent]:
    return _timeline(db, user)


@app.get("/career/skills", response_model=list[SkillOut])
def career_skills(
    db: Session = Depends(get_db),
    user: User = Depends(get_or_create_user),
) -> list[Skill]:
    return _skills(db, user)


@app.get("/career/projects", response_model=list[ProjectSummaryOut])
def career_projects(
    db: Session = Depends(get_db),
    user: User = Depends(get_or_create_user),
) -> list[ProjectSummary]:
    return _projects(db, user)


@app.post("/chat", response_model=ChatOut)
def chat(
    payload: ChatIn,
    db: Session = Depends(get_db),
    user: User = Depends(get_or_create_user),
    settings: Settings = Depends(get_settings),
) -> dict:
    answer, evidence_ids = answer_career_question(db, user, payload.message, settings)
    db.add(ChatMessage(user_id=user.id, role="user", content=payload.message, evidence_ids=[]))
    db.add(ChatMessage(user_id=user.id, role="assistant", content=answer, evidence_ids=evidence_ids))
    db.commit()
    return {"answer": answer, "evidence_ids": evidence_ids}


@app.post("/outputs/{output_type}", response_model=GeneratedOutputOut)
def generate_output(
    output_type: str,
    db: Session = Depends(get_db),
    user: User = Depends(get_or_create_user),
    settings: Settings = Depends(get_settings),
) -> GeneratedOutput:
    existing = (
        db.query(GeneratedOutput)
        .filter(GeneratedOutput.user_id == user.id, GeneratedOutput.type == output_type)
        .order_by(GeneratedOutput.created_at.desc())
        .first()
    )
    if existing:
        return existing
    try:
        output_payload = generate_career_output(db, user, output_type, settings)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    output = GeneratedOutput(user_id=user.id, **output_payload)
    db.add(output)
    db.commit()
    db.refresh(output)
    return output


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


def _outputs(db: Session, user: User) -> list[GeneratedOutput]:
    return (
        db.query(GeneratedOutput)
        .filter(GeneratedOutput.user_id == user.id)
        .order_by(GeneratedOutput.created_at.desc())
        .all()
    )


def _estimate_years(timeline: list[TimelineEvent]) -> float:
    dated = [event.period_start for event in timeline if event.period_start]
    if len(dated) < 2:
        return 0.0
    span_days = (max(dated) - min(dated)).days
    return round(max(span_days / 365, 0.1), 1)
