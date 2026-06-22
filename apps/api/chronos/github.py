from __future__ import annotations

from urllib.parse import urlencode

import httpx
from fastapi import HTTPException
from github import Github
from sqlalchemy.orm import Session

from chronos.config import Settings
from chronos.models import GitHubAccount, Repository, User


def build_login_url(settings: Settings, include_private: bool, state: str) -> str:
    if not settings.github_client_id:
        raise HTTPException(status_code=400, detail="GitHub OAuth is not configured")
    scope = "read:user user:email repo" if include_private else "read:user user:email public_repo"
    query = urlencode(
        {
            "client_id": settings.github_client_id,
            "redirect_uri": f"{settings.api_url}/auth/github/callback",
            "scope": scope,
            "state": state,
            "allow_signup": "true",
        }
    )
    return f"https://github.com/login/oauth/authorize?{query}"


async def exchange_code_for_token(settings: Settings, code: str) -> tuple[str, str | None]:
    if not settings.github_client_id or not settings.github_client_secret:
        raise HTTPException(status_code=400, detail="GitHub OAuth is not configured")

    async with httpx.AsyncClient(timeout=20) as client:
        response = await client.post(
            "https://github.com/login/oauth/access_token",
            headers={"Accept": "application/json"},
            data={
                "client_id": settings.github_client_id,
                "client_secret": settings.github_client_secret,
                "code": code,
                "redirect_uri": f"{settings.api_url}/auth/github/callback",
            },
        )
    response.raise_for_status()
    payload = response.json()
    if "access_token" not in payload:
        raise HTTPException(status_code=400, detail=payload.get("error_description", "OAuth failed"))
    return payload["access_token"], payload.get("scope")


def sync_github_account(db: Session, token: str, scopes: str | None) -> User:
    gh = Github(token.strip())
    try:
        gh_user = gh.get_user()
        github_id = str(gh_user.id)
    except Exception as exc:
        raise HTTPException(status_code=401, detail="GitHub token could not be validated") from exc

    email = gh_user.email
    if not email:
        try:
            emails = [e for e in gh_user.get_emails() if e.primary]
            email = emails[0].email if emails else None
        except Exception:
            email = None

    account = (
        db.query(GitHubAccount).filter(GitHubAccount.github_id == github_id).one_or_none()
    )
    if account:
        user = account.user
        user.name = gh_user.name or gh_user.login
        user.email = email
        user.avatar_url = gh_user.avatar_url
        account.access_token = token.strip()
        account.scopes = scopes
    else:
        user = User(name=gh_user.name or gh_user.login, email=email, avatar_url=gh_user.avatar_url)
        db.add(user)
        db.flush()
        account = GitHubAccount(
            user_id=user.id,
            github_id=github_id,
            login=gh_user.login,
            access_token=token.strip(),
            scopes=scopes,
        )
        db.add(account)
    db.commit()
    db.refresh(user)
    return user


def sync_repositories(db: Session, user: User) -> list[Repository]:
    account = db.query(GitHubAccount).filter(GitHubAccount.user_id == user.id).first()
    if not account:
        return seed_demo_repositories(db, user)

    gh = Github(account.access_token)
    synced: list[Repository] = []
    for repo in gh.get_user().get_repos(affiliation="owner,collaborator,organization_member"):
        existing = (
            db.query(Repository)
            .filter(Repository.user_id == user.id, Repository.github_id == str(repo.id))
            .one_or_none()
        )
        pushed_at = repo.pushed_at.replace(tzinfo=None) if repo.pushed_at else None
        values = {
            "name": repo.name,
            "full_name": repo.full_name,
            "description": repo.description,
            "private": repo.private,
            "fork": repo.fork,
            "clone_url": repo.clone_url,
            "html_url": repo.html_url,
            "default_branch": repo.default_branch,
            "language": repo.language,
            "stars": repo.stargazers_count,
            "pushed_at": pushed_at,
        }
        if existing:
            for key, value in values.items():
                setattr(existing, key, value)
            synced.append(existing)
        else:
            item = Repository(user_id=user.id, github_id=str(repo.id), **values)
            db.add(item)
            synced.append(item)
    db.commit()
    return db.query(Repository).filter(Repository.user_id == user.id).order_by(Repository.full_name).all()


def seed_demo_repositories(db: Session, user: User) -> list[Repository]:
    existing = db.query(Repository).filter(Repository.user_id == user.id).all()
    if existing:
        return existing

    demos = [
        Repository(
            user_id=user.id,
            name="backend-api",
            full_name="demo/backend-api",
            description="FastAPI service with auth, async jobs, Redis queues, and Docker deployment.",
            private=False,
            fork=False,
            clone_url=None,
            html_url="https://github.com/demo/backend-api",
            default_branch="main",
            language="Python",
            stars=12,
            selected=True,
        ),
        Repository(
            user_id=user.id,
            name="insight-dashboard",
            full_name="demo/insight-dashboard",
            description="Next.js analytics dashboard with charts, timelines, and role-aware views.",
            private=False,
            fork=False,
            clone_url=None,
            html_url="https://github.com/demo/insight-dashboard",
            default_branch="main",
            language="TypeScript",
            stars=8,
            selected=True,
        ),
    ]
    db.add_all(demos)
    db.commit()
    return db.query(Repository).filter(Repository.user_id == user.id).order_by(Repository.full_name).all()
