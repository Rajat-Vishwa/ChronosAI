from fastapi.testclient import TestClient

from chronos.main import app


def test_health_endpoint() -> None:
    with TestClient(app) as client:
        response = client.get("/health")
    assert response.status_code == 200
    assert response.json()["ok"] is True


def test_repos_seed_demo_user() -> None:
    with TestClient(app) as client:
        response = client.get("/repos")
    assert response.status_code == 200
    repos = response.json()
    assert len(repos) >= 1
    assert "full_name" in repos[0]
