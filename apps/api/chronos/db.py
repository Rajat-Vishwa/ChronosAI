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
    _ensure_evidence_memory_columns()


def get_db() -> Generator[Session, None, None]:
    db = SessionLocal()
    try:
        yield db
    finally:
        db.close()


def _ensure_evidence_memory_columns() -> None:
    inspector = inspect(engine)
    if "evidence_items" not in inspector.get_table_names():
        return
    existing = {column["name"] for column in inspector.get_columns("evidence_items")}
    statements = []
    if "memory_terms" not in existing:
        statements.append("ALTER TABLE evidence_items ADD COLUMN memory_terms JSON")
    if "memory_vector" not in existing:
        statements.append("ALTER TABLE evidence_items ADD COLUMN memory_vector JSON")
    if not statements:
        return
    with engine.begin() as connection:
        for statement in statements:
            connection.execute(text(statement))
