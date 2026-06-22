from fastapi.testclient import TestClient

from chronos.main import app
from chronos.models import GitHubAccount, Repository, User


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
    def fake_sync_github_account(db, token, scopes):
        user = User(name="Local Dev", email="dev@example.com")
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
    assert "chronos_user_id" in response.cookies
