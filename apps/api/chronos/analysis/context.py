from __future__ import annotations

from collections import Counter
from pathlib import Path

from chronos.analysis.analyzer import AnalysisResult, EvidenceCandidate
from chronos.config import Settings


PRIORITY_NAMES = {
    "readme.md",
    "package.json",
    "pyproject.toml",
    "requirements.txt",
    "dockerfile",
    "docker-compose.yml",
    "docker-compose.yaml",
    "wrangler.toml",
    "wrangler.jsonc",
}


PRIORITY_PARTS = {
    ".github",
    "app",
    "apps",
    "api",
    "backend",
    "frontend",
    "src",
    "lib",
    "server",
    "services",
    "tests",
    "infra",
}


def build_agent_context(repo_path: Path, result: AnalysisResult, settings: Settings) -> dict:
    files = _select_files(repo_path, result, settings.agent_max_files)
    return {
        "repository": {
            "name": result.repository_name,
            "description": result.purpose,
        },
        "deterministic_analysis": {
            "tech_stack": result.tech_stack,
            "architecture": result.architecture,
            "contribution": result.contribution,
            "features": [
                {
                    "title": feature.title,
                    "summary": feature.summary,
                    "category": feature.category,
                    "technologies": feature.technologies,
                    "evidence_local_ids": feature.evidence_local_ids,
                }
                for feature in result.features
            ],
            "skills": result.skills,
            "timeline": result.timeline,
            "ownership": result.ownership,
        },
        "evidence": [_serialize_evidence(item, settings.agent_snippet_chars) for item in result.evidence],
        "files": [_serialize_file(repo_path, path, settings.agent_snippet_chars) for path in files],
        "rules": {
            "evidence_required": True,
            "allowed_evidence_ids": [item.local_id for item in result.evidence],
            "return_json_only": True,
        },
    }


def _select_files(repo_path: Path, result: AnalysisResult, max_files: int) -> list[Path]:
    candidates: list[Path] = []
    seen: set[Path] = set()

    def add(path: Path | str | None) -> None:
        if not path:
            return
        rel = Path(path)
        full = repo_path / rel
        if rel in seen or not full.exists() or not full.is_file():
            return
        seen.add(rel)
        candidates.append(rel)

    for evidence in result.evidence:
        add(evidence.file_path)
        for file_path in evidence.metadata.get("files", [])[:5]:
            add(file_path)

    for path in repo_path.rglob("*"):
        if len(candidates) >= max_files:
            break
        if not path.is_file() or path.stat().st_size > 250_000:
            continue
        rel = path.relative_to(repo_path)
        rel_text = str(rel).replace("\\", "/")
        if any(part in {".git", "node_modules", ".next", ".venv", "__pycache__"} for part in rel.parts):
            continue
        if path.name.lower() in PRIORITY_NAMES or any(part.lower() in PRIORITY_PARTS for part in rel.parts):
            add(rel_text)

    return candidates[:max_files]


def _serialize_evidence(evidence: EvidenceCandidate, snippet_chars: int) -> dict:
    return {
        "local_id": evidence.local_id,
        "kind": evidence.kind,
        "title": evidence.title,
        "summary": evidence.summary,
        "file_path": evidence.file_path,
        "commit_sha": evidence.commit_sha,
        "occurred_at": evidence.occurred_at.isoformat() if evidence.occurred_at else None,
        "metadata": evidence.metadata,
        "snippet": (evidence.snippet or "")[:snippet_chars],
    }


def _serialize_file(repo_path: Path, path: Path, snippet_chars: int) -> dict:
    full_path = repo_path / path
    text = ""
    try:
        text = full_path.read_text(encoding="utf-8", errors="ignore")[:snippet_chars]
    except Exception:
        text = ""
    return {
        "path": str(path).replace("\\", "/"),
        "suffix": path.suffix,
        "size": full_path.stat().st_size if full_path.exists() else 0,
        "signals": _signals(text),
        "snippet": text,
    }


def _signals(text: str) -> list[str]:
    lowered = text.lower()
    checks = {
        "auth": ["jwt", "oauth", "session", "password", "clerk", "auth"],
        "api": ["router", "endpoint", "fastapi", "route", "controller"],
        "data": ["schema", "migration", "sqlalchemy", "prisma", "database"],
        "async": ["queue", "worker", "celery", "background", "task"],
        "ai": ["openai", "embedding", "agent", "llm", "vector"],
        "test": ["pytest", "describe(", "test(", "expect(", "assert "],
    }
    found = []
    for name, needles in checks.items():
        if any(needle in lowered for needle in needles):
            found.append(name)
    return found

