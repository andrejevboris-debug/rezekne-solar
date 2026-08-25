from __future__ import annotations

from dataclasses import dataclass


@dataclass
class RawPost:
    id: str  # e.g. "reddit:t3_abc123" or "github:PDAL/PDAL#4567"
    source: str  # 'reddit' | 'github'
    url: str
    author_hash: str
    posted_at: str  # ISO 8601 UTC
    raw_text: str


@dataclass
class ExtractedItem:
    raw_post_id: str
    is_relevant: bool
    problem: str
    workaround: str
    desired_outcome: str
    mentioned_software: list[str]
