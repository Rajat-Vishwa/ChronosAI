from datetime import datetime
from types import SimpleNamespace

from chronos.analysis.github_metadata import issue_to_evidence, pull_request_to_evidence
from chronos.analysis.jobs import _evidence_url, _github_timeline_events
from chronos.models import Repository


class FakeLabeled:
    def __init__(self, **values):
        self.__dict__.update(values)

    def get_labels(self):
        return [SimpleNamespace(name=value) for value in self.labels]


def test_pull_request_metadata_becomes_evidence() -> None:
    pull = FakeLabeled(
        number=42,
        title="Add async analysis worker",
        state="closed",
        merged=True,
        changed_files=7,
        additions=220,
        deletions=31,
        labels=["feature", "backend"],
        html_url="https://github.com/acme/app/pull/42",
        body="Introduces queue-backed repository analysis.",
        user=SimpleNamespace(login="rajat"),
        merged_at=datetime(2026, 1, 3, 12, 0, 0),
        closed_at=None,
        created_at=datetime(2026, 1, 2, 12, 0, 0),
    )

    evidence = pull_request_to_evidence(pull)

    assert evidence.kind == "pull_request"
    assert evidence.title == "PR #42: Add async analysis worker"
    assert "merged" in evidence.summary
    assert evidence.metadata["html_url"] == "https://github.com/acme/app/pull/42"
    assert evidence.occurred_at == datetime(2026, 1, 3, 12, 0, 0)


def test_issue_metadata_classifies_bug_and_uses_source_url() -> None:
    issue = FakeLabeled(
        number=9,
        title="Fix Redis timeout regression",
        state="closed",
        labels=["bug"],
        html_url="https://github.com/acme/app/issues/9",
        body="Worker crashes when Redis is slow.",
        user=SimpleNamespace(login="rajat"),
        closed_at=datetime(2026, 2, 4, 9, 30, 0),
        created_at=datetime(2026, 2, 1, 9, 30, 0),
    )

    evidence = issue_to_evidence(issue)
    repository = Repository(user_id=1, name="app", full_name="acme/app", private=False, fork=False)

    assert evidence.kind == "issue"
    assert evidence.metadata["issue_type"] == "bug"
    assert _evidence_url(repository, evidence) == "https://github.com/acme/app/issues/9"


def test_github_metadata_creates_timeline_events() -> None:
    issue = FakeLabeled(
        number=9,
        title="Optimize report query",
        state="closed",
        labels=["performance"],
        html_url="https://github.com/acme/app/issues/9",
        body="Query was slow.",
        user=SimpleNamespace(login="rajat"),
        closed_at=datetime(2026, 3, 4, 9, 30, 0),
        created_at=datetime(2026, 3, 1, 9, 30, 0),
    )
    evidence = issue_to_evidence(issue)

    events = _github_timeline_events([evidence])

    assert events == [
        {
            "title": "Issue #9: Optimize report query",
            "summary": evidence.summary,
            "period": "2026-03",
            "technologies": [],
            "evidence_local_ids": [evidence.local_id],
        }
    ]
