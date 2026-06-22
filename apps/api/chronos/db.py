from collections.abc import Generator

from sqlalchemy import create_engine, inspect, text
from sqlalchemy.orm import DeclarativeBase, Session, sessionmaker

from chronos.config import get_settings


class Base(DeclarativeBase):
    pass


def _engine_args(database_url: str) -> dict:
    if database_url.startswith("sqlite"):
        return {"connect_args": {"check_same_thread": False}}
    return {}


settings = get_settings()
engine = create_engine(settings.database_url, future=True, **_engine_args(settings.database_url))
SessionLocal = sessionmaker(bind=engine, autoflush=False, autocommit=False, expire_on_commit=False)


def init_db() -> None:
    from chronos import models  # noqa: F401

    Base.metadata.create_all(bind=engine)
    _ensure_runtime_columns()


def get_db() -> Generator[Session, None, None]:
    db = SessionLocal()
    try:
        yield db
    finally:
        db.close()


def _ensure_runtime_columns() -> None:
    _ensure_columns(
        "evidence_items",
        {
            "memory_terms": "JSON",
            "memory_vector": "JSON",
        },
    )
    _ensure_columns(
        "analysis_jobs",
        {
            "repository_status": "JSON",
        },
    )
    _ensure_columns(
        "repositories",
        {
            "github_account_id": "INTEGER",
            "account_login": "VARCHAR(255)",
            "analysis_status": "VARCHAR(32)",
            "analysis_fingerprint": "VARCHAR(255)",
            "last_analyzed_at": "TIMESTAMP",
            "last_analysis_job_id": "VARCHAR(36)",
            "last_analysis_error": "TEXT",
        },
    )
    with engine.begin() as connection:
        connection.execute(text("UPDATE repositories SET analysis_status = 'new' WHERE analysis_status IS NULL"))
        connection.execute(text("UPDATE analysis_jobs SET repository_status = '{}' WHERE repository_status IS NULL"))


def _ensure_columns(table_name: str, columns: dict[str, str]) -> None:
    inspector = inspect(engine)
    if table_name not in inspector.get_table_names():
        return
    existing = {column["name"] for column in inspector.get_columns(table_name)}
    statements = [
        f"ALTER TABLE {table_name} ADD COLUMN {name} {column_type}"
        for name, column_type in columns.items()
        if name not in existing
    ]
    if not statements:
        return
    with engine.begin() as connection:
        for statement in statements:
            connection.execute(text(statement))
