from datetime import datetime

from fastapi.testclient import TestClient

from chronos.main import app
from chronos.models import AnalysisJob, GitHubAccount, Repository, User


def test_health_endpoint() -> None:
    with TestClient(app) as client:
        response = client.get("/health")
    assert response.status_code == 200
    assert response.json()["ok"] is True


def test_analysis_agents_endpoint_lists_prompts() -> None:
    with TestClient(app) as client:
        response = client.get("/analysis/agents")

    assert response.status_code == 200
    agents = response.json()
    assert {agent["name"] for agent in agents} >= {"repository_agent", "output_writer_agent"}
    assert all(agent["prompt"] for agent in agents)


def test_repos_seed_demo_user() -> None:
    with TestClient(app) as client:
        response = client.get("/repos")
    assert response.status_code == 200
    repos = response.json()
    assert len(repos) >= 1
    assert "full_name" in repos[0]


def test_github_token_connect_sets_local_account(monkeypatch) -> None:
    def fake_sync_github_account(db, token, scopes, user=None):
        user = user or User(name="Local Dev", email="dev@example.com")
        db.add(user)
        db.flush()
        db.add(
            GitHubAccount(
                user_id=user.id,
                github_id="123",
                login="local-dev",
                access_token=token,
                scopes=scopes,
            )
        )
        db.commit()
        db.refresh(user)
        return user

    def fake_sync_repositories(db, user):
        repo = Repository(
            user_id=user.id,
            github_id="456",
            name="private-api",
            full_name="local-dev/private-api",
            private=True,
            fork=False,
            clone_url="https://github.com/local-dev/private-api.git",
            default_branch="main",
        )
        db.add(repo)
        db.commit()
        return [repo]

    monkeypatch.setattr("chronos.main.sync_github_account", fake_sync_github_account)
    monkeypatch.setattr("chronos.main.sync_repositories", fake_sync_repositories)

    with TestClient(app) as client:
        response = client.post("/auth/github/token", json={"token": "github_pat_test_token_1234567890"})

    assert response.status_code == 200
    assert response.json()["login"] == "local-dev"
    assert response.json()["repository_count"] == 1
    assert response.json()["account_count"] == 1
    assert "chronos_user_id" in response.cookies


def test_github_accounts_endpoint_lists_connected_accounts(db_session) -> None:
    user = User(name="Local Dev")
    db_session.add(user)
    db_session.flush()
    db_session.add(
        GitHubAccount(
            user_id=user.id,
            github_id="123",
            login="local-dev",
            access_token="github_pat_secret",
            scopes="pat",
        )
    )
    db_session.commit()

    with TestClient(app) as client:
        client.cookies.set("chronos_user_id", str(user.id))
        response = client.get("/github/accounts")

    assert response.status_code == 200
    assert response.json()[0]["login"] == "local-dev"


def test_repository_selection_can_be_persisted(db_session) -> None:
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
        selected=False,
    )
    db_session.add(repo)
    db_session.commit()

    with TestClient(app) as client:
        client.cookies.set("chronos_user_id", str(user.id))
        response = client.patch(f"/repos/{repo.id}", json={"selected": True})

    db_session.refresh(repo)
    assert response.status_code == 200
    assert response.json()["selected"] is True
    assert repo.selected is True


def test_analysis_jobs_endpoint_lists_recent_jobs(db_session) -> None:
    user = User(name="Local Dev")
    other_user = User(name="Other Dev")
    db_session.add_all([user, other_user])
    db_session.flush()
    first_job = AnalysisJob(
        user_id=user.id,
        status="completed",
        message="Finished",
        repository_ids=[1],
        created_at=datetime(2026, 1, 1, 9, 0, 0),
    )
    second_job = AnalysisJob(
        user_id=user.id,
        status="completed",
        message="Analyzed",
        repository_ids=[2],
        repository_status={"2": {"repository_id": 2, "status": "completed"}},
        created_at=datetime(2026, 1, 1, 10, 0, 0),
    )
    other_job = AnalysisJob(
        user_id=other_user.id,
        status="completed",
        message="Hidden",
        repository_ids=[3],
        created_at=datetime(2026, 1, 1, 11, 0, 0),
    )
    db_session.add_all([first_job, second_job, other_job])
    db_session.commit()

    with TestClient(app) as client:
        client.cookies.set("chronos_user_id", str(user.id))
        response = client.get("/analysis/jobs")

    assert response.status_code == 200
    jobs = response.json()
    assert [job["id"] for job in jobs] == [second_job.id, first_job.id]
    assert jobs[0]["repository_status"]["2"]["status"] == "completed"


def test_chat_endpoint_uses_career_memory_service(monkeypatch) -> None:
    def fake_answer(db, user, message, settings):
        return f"Answered: {message}", ["evidence-1"]

    monkeypatch.setattr("chronos.main.answer_career_question", fake_answer)

    with TestClient(app) as client:
        response = client.post("/chat", json={"message": "What did I build?"})

    assert response.status_code == 200
    assert response.json() == {"answer": "Answered: What did I build?", "evidence_ids": ["evidence-1"]}


def test_output_endpoint_uses_career_output_service(monkeypatch) -> None:
    def fake_output(db, user, output_type, settings):
        return {
            "type": output_type,
            "title": "Generated resume bullets",
            "content": [{"text": "Built Chronos.", "evidence_ids": ["evidence-1"]}],
            "evidence_ids": ["evidence-1"],
        }

    monkeypatch.setattr("chronos.main.generate_career_output", fake_output)

    with TestClient(app) as client:
        response = client.post("/outputs/resume_bullets")

    assert response.status_code == 200
    assert response.json()["title"] == "Generated resume bullets"
    assert response.json()["evidence_ids"] == ["evidence-1"]
