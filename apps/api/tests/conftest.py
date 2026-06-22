import pytest

from chronos.db import SessionLocal, init_db
from chronos.models import (
    AnalysisJob,
    ChatMessage,
    EvidenceItem,
    GeneratedOutput,
    GitHubAccount,
    ProjectSummary,
    Repository,
    Skill,
    TimelineEvent,
    User,
)


MODELS = (
    ChatMessage,
    GeneratedOutput,
    Skill,
    TimelineEvent,
    ProjectSummary,
    EvidenceItem,
    AnalysisJob,
    Repository,
    GitHubAccount,
    User,
)


@pytest.fixture(autouse=True)
def clean_database():
    init_db()
    db = SessionLocal()
    try:
        for model in MODELS:
            db.query(model).delete()
        db.commit()
        yield
    finally:
        for model in MODELS:
            db.query(model).delete()
        db.commit()
        db.close()


@pytest.fixture()
def db_session():
    db = SessionLocal()
    try:
        yield db
    finally:
        db.close()
