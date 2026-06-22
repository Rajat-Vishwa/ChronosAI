from datetime import datetime
from typing import Any

from pydantic import BaseModel, ConfigDict, Field


class RepositoryOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    github_account_id: int | None
    name: str
    full_name: str
    account_login: str | None
    description: str | None
    private: bool
    fork: bool
    html_url: str | None
    default_branch: str | None
    language: str | None
    stars: int
    selected: bool
    analysis_status: str
    analysis_fingerprint: str | None
    last_analyzed_at: datetime | None
    last_analysis_job_id: str | None
    last_analysis_error: str | None
    pushed_at: datetime | None


class AnalysisJobCreate(BaseModel):
    repository_ids: list[int] = Field(min_length=1)


class RepositorySelectionIn(BaseModel):
    selected: bool


class GitHubTokenIn(BaseModel):
    token: str = Field(min_length=20, max_length=512)


class GitHubTokenOut(BaseModel):
    user_id: int
    login: str
    repository_count: int
    account_count: int


class GitHubAccountOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    github_id: str
    login: str
    scopes: str | None
    created_at: datetime
    updated_at: datetime


class AnalysisJobOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: str
    status: str
    progress: float
    message: str
    repository_ids: list[int]
    repository_status: dict[str, Any]
    trace: list[dict[str, Any]]
    error: str | None
    created_at: datetime
    started_at: datetime | None
    finished_at: datetime | None


class AgentCatalogOut(BaseModel):
    name: str
    label: str
    tier: str
    prompt_file: str
    prompt: str | None


class EvidenceOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: str
    kind: str
    title: str
    summary: str
    file_path: str | None
    commit_sha: str | None
    url: str | None
    snippet: str | None
    occurred_at: datetime | None
    memory_terms: list[str]


class ProjectSummaryOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: str
    repository_id: int | None
    title: str
    description: str
    architecture: str
    contribution: str
    tech_stack: list[str]
    achievements: list[dict[str, Any]]
    evidence_ids: list[str]
    created_at: datetime


class TimelineEventOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: str
    title: str
    summary: str
    period_start: datetime | None
    period_end: datetime | None
    technologies: list[str]
    evidence_ids: list[str]


class SkillOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: str
    name: str
    category: str
    level: str
    confidence: float
    evidence_ids: list[str]
    project_ids: list[str]


class CareerProfileOut(BaseModel):
    user: dict[str, Any]
    scorecard: dict[str, Any]
    projects: list[ProjectSummaryOut]
    skills: list[SkillOut]
    timeline: list[TimelineEventOut]
    outputs: list[dict[str, Any]]
    evidence: list[EvidenceOut]


class ChatIn(BaseModel):
    message: str = Field(min_length=1, max_length=2000)


class ChatOut(BaseModel):
    answer: str
    evidence_ids: list[str]


class GeneratedOutputOut(BaseModel):
    id: str
    type: str
    title: str
    content: dict[str, Any] | list[Any]
    evidence_ids: list[str]
    created_at: datetime
