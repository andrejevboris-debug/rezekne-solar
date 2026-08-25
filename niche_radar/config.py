from __future__ import annotations

import os
from dataclasses import dataclass, field
from pathlib import Path

import yaml
from dotenv import load_dotenv

DEFAULT_SOURCES_PATH = Path(__file__).resolve().parent.parent / "config" / "sources.yaml"
DEFAULT_DB_PATH = Path(__file__).resolve().parent.parent / "niche_radar.db"


@dataclass
class RedditConfig:
    subreddits: list[str] = field(default_factory=list)
    lookback_days: int = 60
    limit_per_subreddit: int = 150
    keywords: list[str] = field(default_factory=list)


@dataclass
class GitHubConfig:
    repos: list[str] = field(default_factory=list)
    lookback_days: int = 180
    limit_per_repo: int = 150
    keywords: list[str] = field(default_factory=list)


@dataclass
class SourcesConfig:
    reddit: RedditConfig
    github: GitHubConfig

    @classmethod
    def load(cls, path: Path = DEFAULT_SOURCES_PATH) -> "SourcesConfig":
        with open(path, "r", encoding="utf-8") as f:
            raw = yaml.safe_load(f) or {}
        return cls(
            reddit=RedditConfig(**raw.get("reddit", {})),
            github=GitHubConfig(**raw.get("github", {})),
        )


@dataclass
class Secrets:
    reddit_client_id: str | None
    reddit_client_secret: str | None
    reddit_user_agent: str | None
    github_token: str | None
    anthropic_api_key: str | None
    anthropic_model: str
    hash_salt: str

    @classmethod
    def load(cls) -> "Secrets":
        load_dotenv()
        salt = os.environ.get("NICHE_RADAR_HASH_SALT")
        if not salt:
            raise RuntimeError(
                "NICHE_RADAR_HASH_SALT is not set. Generate one with "
                "`python -c \"import secrets; print(secrets.token_hex(16))\"` "
                "and put it in your .env file."
            )
        return cls(
            reddit_client_id=os.environ.get("REDDIT_CLIENT_ID"),
            reddit_client_secret=os.environ.get("REDDIT_CLIENT_SECRET"),
            reddit_user_agent=os.environ.get("REDDIT_USER_AGENT"),
            github_token=os.environ.get("GITHUB_TOKEN"),
            anthropic_api_key=os.environ.get("ANTHROPIC_API_KEY"),
            anthropic_model=os.environ.get("ANTHROPIC_MODEL", "claude-sonnet-5"),
            hash_salt=salt,
        )
