from __future__ import annotations

from datetime import datetime
from itertools import islice

from github import Github
from sqlalchemy.orm import Session

from chronos.analysis.analyzer import EvidenceCandidate
from chronos.models import GitHubAccount, Repository


def extract_github_repository_evidence(
    db: Session,
    repository: Repository,
    max_items: int,
) -> list[EvidenceCandidate]:
    account = _account_for_repository(db, repository)
    if not account or not account.access_token or not repository.full_name:
        return []

    try:
        repo = Github(account.access_token).get_repo(repository.full_name)
    except Exception:
        return []

    evidence: list[EvidenceCandidate] = []
    evidence.extend(_pull_request_evidence(repo, max_items=max_items))
    evidence.extend(_issue_evidence(repo, max_items=max_items))
    return evidence


def _account_for_repository(db: Session, repository: Repository) -> GitHubAccount | None:
    if repository.github_account_id:
        account = db.get(GitHubAccount, repository.github_account_id)
        if account and account.user_id == repository.user_id:
            return account
    return db.query(GitHubAccount).filter(GitHubAccount.user_id == repository.user_id).first()


def _pull_request_evidence(repo, max_items: int) -> list[EvidenceCandidate]:
    evidence: list[EvidenceCandidate] = []
    try:
        pulls = repo.get_pulls(state="all", sort="updated", direction="desc")
    except Exception:
        return evidence

    for pull in islice(pulls, max_items):
        candidate = pull_request_to_evidence(pull)
        if candidate:
            evidence.append(candidate)
    return evidence


def _issue_evidence(repo, max_items: int) -> list[EvidenceCandidate]:
    evidence: list[EvidenceCandidate] = []
    try:
        issues = repo.get_issues(state="all", sort="updated", direction="desc")
    except Exception:
        return evidence

    for issue in islice(issues, max_items):
        if _safe_attr(issue, "pull_request"):
            continue
        candidate = issue_to_evidence(issue)
        if candidate:
            evidence.append(candidate)
    return evidence


def pull_request_to_evidence(pull) -> EvidenceCandidate | None:
    number = _safe_attr(pull, "number")
    title = _safe_attr(pull, "title") or "Pull request"
    state = _safe_attr(pull, "state") or "unknown"
    merged = bool(_safe_attr(pull, "merged"))
    changed_files = _safe_attr(pull, "changed_files")
    additions = _safe_attr(pull, "additions")
    deletions = _safe_attr(pull, "deletions")
    labels = _labels(pull)
    html_url = _safe_attr(pull, "html_url")
    body = (_safe_attr(pull, "body") or "").strip()
    user = _login(_safe_attr(pull, "user"))
    occurred_at = _naive_datetime(
        _safe_attr(pull, "merged_at") or _safe_attr(pull, "closed_at") or _safe_attr(pull, "created_at")
    )

    summary_parts = [f"{state} pull request"]
    if merged:
        summary_parts.append("merged")
    if changed_files is not None:
        summary_parts.append(f"{changed_files} changed files")
    if additions is not None and deletions is not None:
        summary_parts.append(f"+{additions}/-{deletions}")
    if labels:
        summary_parts.append(f"labels: {', '.join(labels[:5])}")
    if user:
        summary_parts.append(f"author: {user}")

    return EvidenceCandidate(
        kind="pull_request",
        title=f"PR #{number}: {title}" if number else f"PR: {title}",
        summary=", ".join(summary_parts) + ".",
        source_id=f"pr:{number}" if number else html_url,
        snippet=body[:1800] if body else None,
        occurred_at=occurred_at,
        metadata={
            "number": number,
            "state": state,
            "merged": merged,
            "changed_files": changed_files,
            "additions": additions,
            "deletions": deletions,
            "labels": labels,
            "author": user,
            "html_url": html_url,
            "evidence_source": "github_pr",
        },
    )


def issue_to_evidence(issue) -> EvidenceCandidate | None:
    number = _safe_attr(issue, "number")
    title = _safe_attr(issue, "title") or "Issue"
    state = _safe_attr(issue, "state") or "unknown"
    labels = _labels(issue)
    html_url = _safe_attr(issue, "html_url")
    body = (_safe_attr(issue, "body") or "").strip()
    user = _login(_safe_attr(issue, "user"))
    occurred_at = _naive_datetime(_safe_attr(issue, "closed_at") or _safe_attr(issue, "created_at"))

    issue_type = _issue_type(labels, title, body)
    summary_parts = [f"{state} {issue_type} issue"]
    if labels:
        summary_parts.append(f"labels: {', '.join(labels[:5])}")
    if user:
        summary_parts.append(f"author: {user}")

    return EvidenceCandidate(
        kind="issue",
        title=f"Issue #{number}: {title}" if number else f"Issue: {title}",
        summary=", ".join(summary_parts) + ".",
        source_id=f"issue:{number}" if number else html_url,
        snippet=body[:1800] if body else None,
        occurred_at=occurred_at,
        metadata={
            "number": number,
            "state": state,
            "labels": labels,
            "author": user,
            "issue_type": issue_type,
            "html_url": html_url,
            "evidence_source": "github_issue",
        },
    )


def _labels(item) -> list[str]:
    try:
        return [label.name for label in item.get_labels()]
    except Exception:
        labels = _safe_attr(item, "labels") or []
        return [str(_safe_attr(label, "name") or label) for label in labels]


def _issue_type(labels: list[str], title: str, body: str) -> str:
    text = " ".join([*labels, title, body]).lower()
    if any(needle in text for needle in ("bug", "fix", "error", "crash", "regression")):
        return "bug"
    if any(needle in text for needle in ("perf", "performance", "latency", "slow", "optimize")):
        return "performance"
    if any(needle in text for needle in ("security", "vulnerability", "auth", "permission")):
        return "security"
    return "feature"


def _safe_attr(item, name: str):
    try:
        return getattr(item, name)
    except Exception:
        return None


def _login(user) -> str | None:
    if not user:
        return None
    return _safe_attr(user, "login")


def _naive_datetime(value) -> datetime | None:
    if not isinstance(value, datetime):
        return None
    return value.replace(tzinfo=None)
