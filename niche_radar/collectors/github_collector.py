from __future__ import annotations

import logging
import time
from datetime import datetime, timedelta, timezone
from typing import Iterator

import requests

from niche_radar.anonymize import hash_author
from niche_radar.config import GitHubConfig, Secrets
from niche_radar.models import RawPost

log = logging.getLogger(__name__)

API_ROOT = "https://api.github.com"
# Only fetch comments for issues that already matched the keyword filter,
# to avoid one extra API call per issue across an entire repo's history.
MAX_COMMENTS_PER_ISSUE = 10


def _headers(secrets: Secrets) -> dict:
    headers = {
        "Accept": "application/vnd.github+json",
        "X-GitHub-Api-Version": "2022-11-28",
    }
    if secrets.github_token:
        headers["Authorization"] = f"Bearer {secrets.github_token}"
    return headers


def _get(session: requests.Session, url: str, params: dict) -> requests.Response:
    resp = session.get(url, params=params, timeout=30)
    if resp.status_code == 403 and "rate limit" in resp.text.lower():
        reset = int(resp.headers.get("X-RateLimit-Reset", time.time() + 60))
        wait = max(reset - int(time.time()), 1)
        log.warning("GitHub rate limit hit, sleeping %ds", wait)
        time.sleep(wait)
        return _get(session, url, params)
    resp.raise_for_status()
    return resp


def _paginate(session: requests.Session, url: str, params: dict):
    while url:
        resp = _get(session, url, params)
        yield from resp.json()
        url = resp.links.get("next", {}).get("url")
        params = None  # params are already baked into the `next` link


def _matches_keywords(title: str, body: str, keywords: list[str]) -> bool:
    if not keywords:
        return True
    haystack = f"{title}\n{body or ''}".lower()
    return any(kw.lower() in haystack for kw in keywords)


def _fetch_comments_text(session: requests.Session, repo: str, issue_number: int) -> list[str]:
    url = f"{API_ROOT}/repos/{repo}/issues/{issue_number}/comments"
    lines = []
    try:
        for comment in _paginate(session, url, {"per_page": MAX_COMMENTS_PER_ISSUE}):
            author = comment.get("user", {}).get("login") or "[deleted]"
            lines.append(f"COMMENT (@{author}): {comment.get('body') or ''}")
            if len(lines) >= MAX_COMMENTS_PER_ISSUE:
                break
    except requests.HTTPError as e:  # pragma: no cover - defensive
        log.warning("Failed to fetch comments for %s#%d: %s", repo, issue_number, e)
    return lines


def collect_github(cfg: GitHubConfig, secrets: Secrets) -> Iterator[RawPost]:
    session = requests.Session()
    session.headers.update(_headers(secrets))
    if not secrets.github_token:
        log.warning(
            "No GITHUB_TOKEN set; using unauthenticated GitHub API (60 req/hr limit)."
        )

    since = datetime.now(timezone.utc) - timedelta(days=cfg.lookback_days)

    for repo in cfg.repos:
        log.info("Collecting issues for %s (since %s)", repo, since.date())
        url = f"{API_ROOT}/repos/{repo}/issues"
        params = {
            "state": "all",
            "since": since.strftime("%Y-%m-%dT%H:%M:%SZ"),
            "per_page": 100,
            "sort": "created",
            "direction": "desc",
        }
        count = 0
        seen = 0
        for issue in _paginate(session, url, params):
            seen += 1
            if seen > cfg.limit_per_repo:
                break
            if "pull_request" in issue:
                continue  # PRs show up in the issues endpoint too; skip them
            title = issue.get("title") or ""
            body = issue.get("body") or ""
            if not _matches_keywords(title, body, cfg.keywords):
                continue

            comment_lines = []
            if issue.get("comments", 0) > 0:
                comment_lines = _fetch_comments_text(session, repo, issue["number"])
            raw_text = "\n\n".join([f"TITLE: {title}", f"BODY: {body or '(no body)'}", *comment_lines])

            author_login = issue.get("user", {}).get("login")
            issue_id = f"github:{repo}#{issue['number']}"
            yield RawPost(
                id=issue_id,
                source="github",
                url=issue["html_url"],
                author_hash=hash_author(author_login, secrets.hash_salt, fallback_seed=issue_id),
                posted_at=issue["created_at"],
                raw_text=raw_text,
            )
            count += 1
        log.info("%s: %d matching issues", repo, count)
