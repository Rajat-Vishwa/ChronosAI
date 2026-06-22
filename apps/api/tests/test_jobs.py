from chronos.analysis.jobs import _clone_url_for_repository, _rewrite_agent_output_evidence
from chronos.models import GitHubAccount, Repository, User


def test_private_clone_url_uses_stored_pat(db_session) -> None:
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
    repo = Repository(
        user_id=user.id,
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
