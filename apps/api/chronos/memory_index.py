from __future__ import annotations

import hashlib
import json
import math
import re
from collections import Counter
from dataclasses import dataclass

from sqlalchemy.orm import Session

from chronos.models import EvidenceItem


VECTOR_DIMS = 96
MAX_TERMS = 160

SYNONYMS = {
    "auth": {"authentication", "identity", "login", "oauth", "jwt", "session", "security"},
    "authentication": {"auth", "identity", "login", "oauth", "jwt", "session", "security"},
    "identity": {"auth", "authentication", "login", "oauth", "jwt", "session", "security"},
    "jwt": {"auth", "authentication", "identity", "login", "oauth", "session", "security"},
    "session": {"auth", "authentication", "identity", "login", "oauth", "jwt", "security"},
    "login": {"auth", "authentication", "identity", "oauth", "session"},
    "security": {"auth", "authentication", "jwt", "session", "oauth"},
    "queue": {"worker", "job", "task", "async", "background", "redis", "celery", "rq"},
    "worker": {"queue", "job", "task", "async", "background", "redis", "celery", "rq"},
    "async": {"queue", "worker", "job", "task", "background"},
    "deploy": {"deployment", "release", "ci", "cd", "docker", "container", "workflow"},
    "deployment": {"deploy", "release", "ci", "cd", "docker", "container", "workflow"},
    "container": {"docker", "compose", "image", "runtime", "deployment"},
    "docker": {"container", "compose", "image", "runtime", "deployment"},
    "test": {"testing", "verification", "pytest", "vitest", "playwright", "coverage", "quality"},
    "testing": {"test", "verification", "pytest", "vitest", "playwright", "coverage", "quality"},
    "verification": {"test", "testing", "quality", "coverage"},
    "database": {"data", "sql", "postgres", "postgresql", "sqlalchemy", "schema", "persistence"},
    "data": {"database", "sql", "postgres", "postgresql", "sqlalchemy", "schema", "persistence"},
    "api": {"endpoint", "route", "controller", "backend", "fastapi", "service"},
    "backend": {"api", "endpoint", "route", "controller", "fastapi", "service"},
    "frontend": {"react", "next", "nextjs", "ui", "component", "dashboard"},
    "ui": {"frontend", "react", "next", "nextjs", "component", "dashboard"},
    "ai": {"llm", "agent", "openai", "model", "prompt", "embedding", "retrieval"},
    "agent": {"ai", "llm", "openai", "model", "prompt", "workflow"},
    "timeline": {"history", "month", "activity", "career", "evolution"},
    "resume": {"career", "achievement", "bullet", "linkedin", "portfolio", "story"},
    "achievement": {"career", "resume", "bullet", "impact", "portfolio", "story"},
}

KIND_BOOSTS = {
    "agent_analysis": 0.12,
    "project_signal": 0.08,
    "code_structure": 0.07,
    "diff": 0.07,
    "pull_request": 0.07,
    "issue": 0.04,
    "commit": 0.03,
}


@dataclass(frozen=True)
class MemoryIndex:
    terms: list[str]
    vector: list[float]


def build_evidence_memory_index(
    *,
    kind: str | None = None,
    title: str | None = None,
    summary: str | None = None,
    file_path: str | None = None,
    commit_sha: str | None = None,
    snippet: str | None = None,
    metadata: dict | None = None,
) -> MemoryIndex:
    terms = _expanded_terms(
        _tokenize(
            " ".join(
                value
                for value in (
                    kind or "",
                    title or "",
                    summary or "",
                    file_path or "",
                    commit_sha or "",
                    snippet or "",
                    _metadata_text(metadata or {}),
                )
                if value
            )
        )
    )
    return MemoryIndex(terms=terms[:MAX_TERMS], vector=_vectorize(terms))


def build_item_memory_index(item: EvidenceItem) -> MemoryIndex:
    return build_evidence_memory_index(
        kind=item.kind,
        title=item.title,
        summary=item.summary,
        file_path=item.file_path,
        commit_sha=item.commit_sha,
        snippet=item.snippet,
        metadata=item.evidence_metadata,
    )


def ensure_evidence_memory_index(db: Session, evidence: list[EvidenceItem]) -> None:
    changed = False
    for item in evidence:
        if item.memory_vector and item.memory_terms:
            continue
        index = build_item_memory_index(item)
        item.memory_terms = index.terms
        item.memory_vector = index.vector
        changed = True
    if changed:
        db.commit()


def rank_evidence(evidence: list[EvidenceItem], query: str, limit: int) -> list[EvidenceItem]:
    query_index = build_evidence_memory_index(title=query)
    query_terms = set(query_index.terms)
    scored = []
    for index, item in enumerate(evidence):
        item_vector = item.memory_vector or build_item_memory_index(item).vector
        item_terms = set(item.memory_terms or build_item_memory_index(item).terms)
        vector_score = _cosine(query_index.vector, item_vector)
        lexical_score = _lexical_overlap(query_terms, item_terms)
        kind_score = KIND_BOOSTS.get(item.kind, 0.0)
        path_score = 0.03 if item.file_path else 0.0
        recency_score = max(0, 20 - index) * 0.002
        scored.append((vector_score + lexical_score + kind_score + path_score + recency_score, index, item))
    scored.sort(key=lambda row: (-row[0], row[1]))
    return [item for _, _, item in scored[:limit]]


def _expanded_terms(base_terms: list[str]) -> list[str]:
    counts: Counter[str] = Counter(base_terms)
    for term in list(counts):
        for synonym in SYNONYMS.get(term, set()):
            counts[synonym] += max(1, counts[term] // 2)
    return [term for term, _ in counts.most_common(MAX_TERMS)]


def _tokenize(text: str) -> list[str]:
    normalized = re.sub(r"([a-z0-9])([A-Z])", r"\1 \2", text)
    tokens = []
    for token in re.findall(r"[A-Za-z0-9][A-Za-z0-9_.+\-/]{1,}", normalized.lower()):
        tokens.extend(part for part in re.split(r"[\s_.+\-/]+", token) if len(part) >= 2)
    return [token for token in tokens if not token.isdigit()]


def _metadata_text(metadata: dict) -> str:
    try:
        return json.dumps(metadata, sort_keys=True, default=str)
    except TypeError:
        return str(metadata)


def _vectorize(terms: list[str]) -> list[float]:
    vector = [0.0] * VECTOR_DIMS
    counts = Counter(terms)
    for term, count in counts.items():
        digest = hashlib.blake2b(term.encode("utf-8"), digest_size=8).digest()
        bucket = int.from_bytes(digest[:4], "big") % VECTOR_DIMS
        sign = 1.0 if digest[4] % 2 == 0 else -1.0
        vector[bucket] += sign * (1.0 + math.log(count))
    norm = math.sqrt(sum(value * value for value in vector))
    if not norm:
        return vector
    return [round(value / norm, 6) for value in vector]


def _cosine(left: list[float], right: list[float]) -> float:
    if not left or not right:
        return 0.0
    return sum(left_value * right_value for left_value, right_value in zip(left, right, strict=False))


def _lexical_overlap(query_terms: set[str], item_terms: set[str]) -> float:
    if not query_terms or not item_terms:
        return 0.0
    overlap = len(query_terms & item_terms)
    return min(0.35, overlap / max(len(query_terms), 1) * 0.35)
