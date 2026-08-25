from __future__ import annotations

import logging
from datetime import datetime, timedelta, timezone
from typing import Iterator

import praw

from niche_radar.anonymize import hash_author
from niche_radar.config import RedditConfig, Secrets
from niche_radar.models import RawPost

log = logging.getLogger(__name__)

# How many of a submission's top-level comments to fold into raw_text.
# Workarounds are frequently posted as replies rather than in the submission
# body itself, so a handful of top comments materially improves Extract's
# ability to fill in `workaround`.
MAX_COMMENTS_PER_POST = 6


def _matches_keywords(title: str, body: str, keywords: list[str]) -> bool:
    if not keywords:
        return True
    haystack = f"{title}\n{body}".lower()
    return any(kw.lower() in haystack for kw in keywords)


def _build_raw_text(submission) -> str:
    parts = [f"TITLE: {submission.title}", f"BODY: {submission.selftext or '(no body)'}"]
    try:
        submission.comments.replace_more(limit=0)
        top_comments = sorted(submission.comments.list(), key=lambda c: c.score, reverse=True)[
            :MAX_COMMENTS_PER_POST
        ]
        for c in top_comments:
            author = str(c.author) if c.author else "[deleted]"
            parts.append(f"COMMENT (u/{author}, score {c.score}): {c.body}")
    except Exception as e:  # pragma: no cover - defensive, comment fetch is best-effort
        log.warning("Failed to fetch comments for %s: %s", submission.id, e)
    return "\n\n".join(parts)


def collect_reddit(cfg: RedditConfig, secrets: Secrets) -> Iterator[RawPost]:
    if not (secrets.reddit_client_id and secrets.reddit_client_secret and secrets.reddit_user_agent):
        raise RuntimeError(
            "Reddit credentials missing. Set REDDIT_CLIENT_ID, REDDIT_CLIENT_SECRET, "
            "REDDIT_USER_AGENT in .env."
        )

    reddit = praw.Reddit(
        client_id=secrets.reddit_client_id,
        client_secret=secrets.reddit_client_secret,
        user_agent=secrets.reddit_user_agent,
    )
    reddit.read_only = True

    cutoff = datetime.now(timezone.utc) - timedelta(days=cfg.lookback_days)

    for subreddit_name in cfg.subreddits:
        log.info("Collecting r/%s (last %d days)", subreddit_name, cfg.lookback_days)
        subreddit = reddit.subreddit(subreddit_name)
        count = 0
        for submission in subreddit.new(limit=cfg.limit_per_subreddit):
            posted_at = datetime.fromtimestamp(submission.created_utc, tz=timezone.utc)
            if posted_at < cutoff:
                # r/new is reverse-chronological; once we're past the cutoff
                # everything after is older still, so stop this subreddit.
                break
            if not _matches_keywords(submission.title, submission.selftext or "", cfg.keywords):
                continue

            author_name = str(submission.author) if submission.author else None
            yield RawPost(
                id=f"reddit:{submission.id}",
                source="reddit",
                url=f"https://www.reddit.com{submission.permalink}",
                author_hash=hash_author(author_name, secrets.hash_salt, fallback_seed=submission.id),
                posted_at=posted_at.isoformat(),
                raw_text=_build_raw_text(submission),
            )
            count += 1
        log.info("r/%s: %d matching posts", subreddit_name, count)
