from __future__ import annotations

from collections.abc import Iterable

from chronos.memory_index import build_evidence_memory_index


STOPWORDS = {
    "about",
    "across",
    "agent",
    "analysis",
    "backed",
    "based",
    "built",
    "career",
    "claim",
    "code",
    "concrete",
    "created",
    "delivered",
    "developer",
    "evidence",
    "feature",
    "features",
    "found",
    "from",
    "generated",
    "implemented",
    "improved",
    "memory",
    "owned",
    "project",
    "purpose",
    "reconstructed",
    "repository",
    "software",
    "system",
    "systems",
    "used",
    "using",
    "work",
}


def claim_supported_by_evidence(
    claim: str,
    evidence_texts: Iterable[str],
    evidence_terms: Iterable[str] | None = None,
    *,
    min_overlap: int = 1,
) -> bool:
    claim_terms = _specific_terms(build_evidence_memory_index(title=claim).terms)
    if not claim_terms:
        return True

    support_terms = set(evidence_terms or [])
    for text in evidence_texts:
        support_terms.update(build_evidence_memory_index(title=text).terms)

    return len(claim_terms & support_terms) >= min_overlap


def claim_text_from_value(value) -> str:
    if isinstance(value, dict):
        parts = []
        for key, item in value.items():
            if key in {"evidence_ids", "evidence_local_ids", "technologies", "period", "confidence"}:
                continue
            parts.append(claim_text_from_value(item))
        return " ".join(part for part in parts if part)
    if isinstance(value, list):
        return " ".join(claim_text_from_value(item) for item in value)
    return str(value or "")


def _specific_terms(terms: list[str]) -> set[str]:
    return {term for term in terms if len(term) >= 3 and term not in STOPWORDS}
