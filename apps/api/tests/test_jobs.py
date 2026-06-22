from chronos.analysis.jobs import (
    _clear_repository_memory,
    _clone_url_for_repository,
    _rewrite_agent_output_evidence,
    run_analysis_job,
)
from chronos.config import Settings
from chronos.github import repository_fingerprint
from chronos.models import (
    AnalysisJob,
    EvidenceItem,
    GeneratedOutput,
    GitHubAccount,
    ProjectSummary,
    Repository,
    Skill,
    TimelineEvent,
    User,
)


def test_private_clone_url_uses_stored_pat(db_session) -> None:
    user = User(name="Local Dev")
    db_session.add(user)
    db_session.flush()
    account = GitHubAccount(
        user_id=user.id,
        github_id="123",
        login="local-dev",
        access_token="github_pat_secret",
        scopes="pat",
    )
    db_session.add(account)
    db_session.flush()
    repo = Repository(
        user_id=user.id,
        github_account_id=account.id,
        github_id="456",
        name="private-api",
        full_name="local-dev/private-api",
        private=True,
        fork=False,
        clone_url="https://github.com/local-dev/private-api.git",
    )
    db_session.add(repo)
    db_session.commit()

    clone_url = _clone_url_for_repository(db_session, repo)

    assert clone_url == "https://x-access-token:github_pat_secret@github.com/local-dev/private-api.git"


def test_private_clone_url_uses_repository_specific_account(db_session) -> None:
    user = User(name="Local Dev")
    db_session.add(user)
    db_session.flush()
    first = GitHubAccount(
        user_id=user.id,
        github_id="123",
        login="first",
        access_token="first_pat",
        scopes="pat",
    )
    second = GitHubAccount(
        user_id=user.id,
        github_id="789",
        login="second",
        access_token="second_pat",
        scopes="pat",
    )
    db_session.add_all([first, second])
    db_session.flush()
    repo = Repository(
        user_id=user.id,
        github_account_id=second.id,
        github_id="456",
        name="private-api",
        full_name="second/private-api",
        private=True,
        fork=False,
        clone_url="https://github.com/second/private-api.git",
    )
    db_session.add(repo)
    db_session.commit()

    clone_url = _clone_url_for_repository(db_session, repo)

    assert clone_url == "https://x-access-token:second_pat@github.com/second/private-api.git"


def test_agent_output_evidence_is_rewritten_to_database_ids() -> None:
    content = [
        {"text": "Evidence-backed bullet", "evidence_local_ids": ["local-1", "missing"]},
        {"text": "Nested story", "details": {"evidence_local_ids": ["local-2"]}},
    ]

    rewritten, evidence_ids = _rewrite_agent_output_evidence(
        content,
        {"local-1": "db-1", "local-2": "db-2"},
    )

    assert evidence_ids == ["db-1", "db-2"]
    assert rewritten == [
        {"text": "Evidence-backed bullet", "evidence_ids": ["db-1"]},
        {"text": "Nested story", "details": {"evidence_ids": ["db-2"]}},
    ]


def test_clear_repository_memory_removes_stale_derived_artifacts(db_session) -> None:
    user = User(name="Local Dev")
    db_session.add(user)
    db_session.flush()
    repo = Repository(
        user_id=user.id,
        github_id="456",
        name="private-api",
        full_name="local-dev/private-api",
        private=False,
        fork=False,
    )
    other_repo = Repository(
        user_id=user.id,
        github_id="789",
        name="dashboard",
        full_name="local-dev/dashboard",
        private=False,
        fork=False,
    )
    db_session.add_all([repo, other_repo])
    db_session.flush()
    evidence = EvidenceItem(
        user_id=user.id,
        repository_id=repo.id,
        kind="feature",
        title="Old evidence",
        summary="Old repo memory",
    )
    other_evidence = EvidenceItem(
        user_id=user.id,
        repository_id=other_repo.id,
        kind="feature",
        title="Other evidence",
        summary="Other repo memory",
    )
    db_session.add_all([evidence, other_evidence])
    db_session.flush()
    project = ProjectSummary(
        user_id=user.id,
        repository_id=repo.id,
        title=repo.full_name,
        description="Old project",
        architecture="Old architecture",
        contribution="Old contribution",
        tech_stack=["Python"],
        achievements=[],
        evidence_ids=[evidence.id],
    )
    db_session.add(project)
    db_session.flush()
    db_session.add_all(
        [
            Skill(
                user_id=user.id,
                name="FastAPI",
                category="Framework",
                level="Advanced",
                confidence=0.9,
                evidence_ids=[evidence.id],
                project_ids=[project.id],
            ),
            TimelineEvent(
                user_id=user.id,
                title="Old event",
                summary="Old timeline",
                evidence_ids=[evidence.id],
            ),
            GeneratedOutput(
                user_id=user.id,
                type="resume_bullets",
                title="Old output",
                content=[{"text": "Old", "evidence_ids": [evidence.id]}],
                evidence_ids=[evidence.id],
            ),
            GeneratedOutput(
                user_id=user.id,
                type="resume_bullets",
                title="Other output",
                content=[{"text": "Other", "evidence_ids": [other_evidence.id]}],
                evidence_ids=[other_evidence.id],
            ),
        ]
    )
    db_session.commit()

    _clear_repository_memory(db_session, user.id, repo)

    assert db_session.query(EvidenceItem).filter(EvidenceItem.repository_id == repo.id).count() == 0
    assert db_session.query(ProjectSummary).filter(ProjectSummary.repository_id == repo.id).count() == 0
    assert db_session.query(Skill).filter(Skill.user_id == user.id).count() == 0
    assert db_session.query(TimelineEvent).filter(TimelineEvent.user_id == user.id).count() == 0
    remaining_outputs = db_session.query(GeneratedOutput).filter(GeneratedOutput.user_id == user.id).all()
    assert [output.title for output in remaining_outputs] == ["Other output"]
    assert db_session.query(EvidenceItem).filter(EvidenceItem.repository_id == other_repo.id).count() == 1


def test_run_analysis_job_reuses_completed_repository(monkeypatch, db_session) -> None:
    user = User(name="Local Dev")
    db_session.add(user)
    db_session.flush()
    repo = Repository(
        user_id=user.id,
        github_id="456",
        name="private-api",
        full_name="local-dev/private-api",
        private=False,
        fork=False,
        clone_url=None,
        default_branch="main",
        analysis_status="analyzed",
    )
    fingerprint = repository_fingerprint(repo.github_id, repo.full_name, repo.default_branch, repo.pushed_at)
    repo.analysis_fingerprint = fingerprint
    db_session.add(repo)
    db_session.flush()
    project = ProjectSummary(
        user_id=user.id,
        repository_id=repo.id,
        title=repo.full_name,
        description="Existing analysis",
        architecture="Existing architecture",
        contribution="Existing contribution",
        tech_stack=["Python"],
        achievements=[],
        evidence_ids=[],
    )
    db_session.add(project)
    job = AnalysisJob(user_id=user.id, repository_ids=[repo.id])
    db_session.add(job)
    db_session.commit()

    def fail_analysis(*args, **kwargs):
        raise AssertionError("completed repositories should not be analyzed again")

    monkeypatch.setattr("chronos.analysis.jobs._analyze_single_repository", fail_analysis)
    monkeypatch.setattr(
        "chronos.analysis.jobs.get_settings",
        lambda: Settings(CHRONOS_AGENT_ANALYSIS_ENABLED=False),
    )

    run_analysis_job(job.id)
    db_session.refresh(job)
    db_session.refresh(repo)

    assert job.status == "completed"
    assert job.repository_status[str(repo.id)]["status"] == "reused"
    assert repo.analysis_status == "analyzed"


def test_run_analysis_job_marks_repo_failed_and_continues(monkeypatch, db_session) -> None:
    user = User(name="Local Dev")
    db_session.add(user)
    db_session.flush()
    broken = Repository(
        user_id=user.id,
        github_id="broken",
        name="broken",
        full_name="local-dev/broken",
        private=False,
        fork=False,
        clone_url=None,
        default_branch="main",
        analysis_status="new",
    )
    good = Repository(
        user_id=user.id,
        github_id="good",
        name="good",
        full_name="local-dev/good",
        private=False,
        fork=False,
        clone_url=None,
        default_branch="main",
        analysis_status="analyzed",
    )
    db_session.add_all([broken, good])
    db_session.flush()
    good.analysis_fingerprint = repository_fingerprint(
        good.github_id,
        good.full_name,
        good.default_branch,
        good.pushed_at,
    )
    project = ProjectSummary(
        user_id=user.id,
        repository_id=good.id,
        title=good.full_name,
        description="Existing analysis",
        architecture="Existing architecture",
        contribution="Existing contribution",
        tech_stack=["Python"],
        achievements=[],
        evidence_ids=[],
    )
    db_session.add(project)
    job = AnalysisJob(user_id=user.id, repository_ids=[broken.id, good.id])
    db_session.add(job)
    db_session.commit()

    def fail_broken(db, job, repository):
        if repository.id == broken.id:
            raise RuntimeError("repo exploded")
        raise AssertionError("good repo should be reused")

    monkeypatch.setattr("chronos.analysis.jobs._analyze_single_repository", fail_broken)
    monkeypatch.setattr(
        "chronos.analysis.jobs.get_settings",
        lambda: Settings(CHRONOS_AGENT_ANALYSIS_ENABLED=False),
    )

    run_analysis_job(job.id)
    db_session.refresh(job)
    db_session.refresh(broken)
    db_session.refresh(good)

    assert job.status == "completed"
    assert "1 failed repos" in job.message
    assert broken.analysis_status == "failed"
    assert broken.last_analysis_error == "repo exploded"
    assert job.repository_status[str(broken.id)]["status"] == "failed"
    assert job.repository_status[str(good.id)]["status"] == "reused"
    assert good.analysis_status == "analyzed"
