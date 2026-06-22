from pathlib import Path

from git import Repo

from chronos.analysis.analyzer import analyze_repository, detect_stack, extract_code_structure, extract_git_history


def test_detect_stack_reads_manifests(tmp_path: Path) -> None:
    (tmp_path / "package.json").write_text(
        '{"dependencies":{"next":"latest","react":"latest"},"devDependencies":{"typescript":"latest"}}',
        encoding="utf-8",
    )
    (tmp_path / "Dockerfile").write_text("FROM node:22-alpine\n", encoding="utf-8")
    stack, evidence = detect_stack(tmp_path, [Path("package.json"), Path("Dockerfile")])

    assert "Next.js" in stack
    assert "React" in stack
    assert "Docker" in stack
    assert evidence


def test_analysis_infers_features_from_code_not_commit_messages(tmp_path: Path) -> None:
    repo = Repo.init(tmp_path)
    (tmp_path / "requirements.txt").write_text("fastapi\nredis\npytest\nsqlalchemy\n", encoding="utf-8")
    (tmp_path / "Dockerfile").write_text("FROM python:3.11-slim\n", encoding="utf-8")
    (tmp_path / "app").mkdir()
    (tmp_path / "app" / "auth.py").write_text(
        "from fastapi import APIRouter\n"
        "router = APIRouter()\n"
        "JWT_SECRET='dev'\n\n"
        "@router.post('/login')\n"
        "def login():\n"
        "    return {'ok': True}\n",
        encoding="utf-8",
    )
    (tmp_path / "app" / "worker.py").write_text("def run_job():\n    return 'queued'\n", encoding="utf-8")
    (tmp_path / "tests").mkdir()
    (tmp_path / "tests" / "test_auth.py").write_text("def test_auth():\n    assert True\n", encoding="utf-8")
    repo.index.add(["requirements.txt", "Dockerfile", "app/auth.py", "app/worker.py", "tests/test_auth.py"])
    repo.index.commit("misc")

    result = analyze_repository(tmp_path, "demo/backend-api", "Backend API")

    titles = {feature.title for feature in result.features}
    assert "Authentication and identity flows" in titles
    assert "Background jobs and asynchronous processing" in titles
    assert "Automated testing coverage" in titles
    assert "Structured API route surface" in titles
    assert "Structured automated test surface" in titles
    assert "FastAPI" in result.tech_stack
    assert any(skill["evidence_local_ids"] for skill in result.skills)


def test_extract_code_structure_reads_python_and_next_routes(tmp_path: Path) -> None:
    (tmp_path / "app").mkdir()
    (tmp_path / "app" / "api.py").write_text(
        "from fastapi import APIRouter\n"
        "router = APIRouter()\n\n"
        "@router.post('/jobs')\n"
        "def create_job():\n"
        "    return {'ok': True}\n\n"
        "class JobService:\n"
        "    pass\n",
        encoding="utf-8",
    )
    (tmp_path / "app" / "api" / "reports").mkdir(parents=True)
    (tmp_path / "app" / "api" / "reports" / "route.ts").write_text(
        "export async function GET() { return Response.json({ ok: true }) }\n"
        "export const helper = () => true\n",
        encoding="utf-8",
    )
    files = [Path("app/api.py"), Path("app/api/reports/route.ts")]

    evidence = extract_code_structure(tmp_path, files)

    by_path = {item.file_path: item for item in evidence}
    assert by_path["app/api.py"].metadata["routes"] == [{"method": "POST", "path": "/jobs", "handler": "create_job"}]
    assert "JobService" in by_path["app/api.py"].metadata["classes"]
    assert by_path["app/api/reports/route.ts"].metadata["routes"] == [
        {"method": "GET", "path": "/reports", "handler": "GET"}
    ]


def test_git_history_extracts_diff_and_file_evolution_evidence(tmp_path: Path) -> None:
    repo = Repo.init(tmp_path)
    (tmp_path / "app.py").write_text("def run():\n    return 'v1'\n", encoding="utf-8")
    repo.index.add(["app.py"])
    repo.index.commit("misc")
    (tmp_path / "app.py").write_text("def run():\n    return 'v2'\n", encoding="utf-8")
    repo.index.add(["app.py"])
    repo.index.commit("misc")

    evidence, ownership, month_activity = extract_git_history(tmp_path)

    kinds = {item.kind for item in evidence}
    diff = next(item for item in evidence if item.kind == "diff")
    evolution = next(item for item in evidence if item.kind == "file_evolution")
    assert "commit" in kinds
    assert "diff" in kinds
    assert "file_evolution" in kinds
    assert "return 'v2'" in diff.snippet
    assert evolution.file_path == "app.py"
    assert evolution.metadata["commit_count"] == 2
    assert ownership
    assert month_activity
