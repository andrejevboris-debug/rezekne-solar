from __future__ import annotations

import argparse
import json
import logging
from datetime import datetime, timezone
from pathlib import Path

from niche_radar.collectors.github_collector import collect_github
from niche_radar.collectors.reddit_collector import collect_reddit
from niche_radar.config import DEFAULT_DB_PATH, DEFAULT_SOURCES_PATH, Secrets, SourcesConfig
from niche_radar.db import (
    fetch_extracted_for_review,
    fetch_unextracted_raw_posts,
    insert_extracted_item,
    insert_raw_post,
    open_db,
)
from niche_radar.extraction.extractor import Extractor

log = logging.getLogger("niche_radar")


def cmd_collect(args: argparse.Namespace) -> None:
    sources = SourcesConfig.load(Path(args.config))
    secrets = Secrets.load()

    new_count = 0
    seen_count = 0
    with open_db(Path(args.db)) as conn:
        if args.source in ("reddit", "all"):
            for post in collect_reddit(sources.reddit, secrets):
                seen_count += 1
                if insert_raw_post(conn, post):
                    new_count += 1
        if args.source in ("github", "all"):
            for post in collect_github(sources.github, secrets):
                seen_count += 1
                if insert_raw_post(conn, post):
                    new_count += 1

    log.info("Collect done: %d posts matched filters, %d new (rest already in DB).", seen_count, new_count)


def cmd_extract(args: argparse.Namespace) -> None:
    secrets = Secrets.load()
    extractor = Extractor(secrets)

    with open_db(Path(args.db)) as conn:
        rows = fetch_unextracted_raw_posts(conn, limit=args.limit)
        log.info("Extracting %d unprocessed raw posts...", len(rows))
        for i, row in enumerate(rows, 1):
            item = extractor.extract(row["id"], row["raw_text"])
            insert_extracted_item(conn, item)
            conn.commit()  # persist incrementally so a crash mid-run loses no progress
            log.info(
                "[%d/%d] %s relevant=%s problem=%r",
                i,
                len(rows),
                row["id"],
                item.is_relevant,
                item.problem[:80],
            )


def cmd_run(args: argparse.Namespace) -> None:
    cmd_collect(args)
    cmd_extract(args)


def cmd_export(args: argparse.Namespace) -> None:
    with open_db(Path(args.db)) as conn:
        rows = fetch_extracted_for_review(conn, limit=args.limit, relevant_only=not args.include_irrelevant)

    out_path = Path(args.out)
    out_path.parent.mkdir(parents=True, exist_ok=True)
    with open(out_path, "w", encoding="utf-8") as f:
        f.write(f"# Niche Radar — extraction sample ({len(rows)} items)\n\n")
        f.write(f"Generated {datetime.now(timezone.utc).isoformat()}\n\n---\n\n")
        for row in rows:
            software = ", ".join(json.loads(row["mentioned_software"]) or []) or "—"
            f.write(f"## {row['source']} · {row['posted_at']}\n\n")
            f.write(f"- URL: {row['url']}\n")
            f.write(f"- Author hash: `{row['author_hash']}`\n")
            f.write(f"- Relevant: {bool(row['is_relevant'])}\n")
            f.write(f"- **Problem**: {row['problem'] or '—'}\n")
            f.write(f"- **Workaround**: {row['workaround'] or '—'}\n")
            f.write(f"- **Desired outcome**: {row['desired_outcome'] or '—'}\n")
            f.write(f"- **Mentioned software**: {software}\n")
            excerpt = row["raw_text"][:500].replace("\n", " ")
            f.write(f"- Raw text excerpt: {excerpt}...\n\n")
            f.write("---\n\n")

    log.info("Wrote %d items to %s", len(rows), out_path)


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="niche-radar")
    parser.add_argument("--db", default=str(DEFAULT_DB_PATH), help="SQLite DB path")
    parser.add_argument("-v", "--verbose", action="store_true")
    sub = parser.add_subparsers(dest="command", required=True)

    p_collect = sub.add_parser("collect", help="Collect raw posts/issues into the DB")
    p_collect.add_argument("--config", default=str(DEFAULT_SOURCES_PATH))
    p_collect.add_argument("--source", choices=["reddit", "github", "all"], default="all")
    p_collect.set_defaults(func=cmd_collect)

    p_extract = sub.add_parser("extract", help="Run LLM extraction on unprocessed raw posts")
    p_extract.add_argument("--limit", type=int, default=None)
    p_extract.set_defaults(func=cmd_extract)

    p_run = sub.add_parser("run", help="collect + extract in one go")
    p_run.add_argument("--config", default=str(DEFAULT_SOURCES_PATH))
    p_run.add_argument("--source", choices=["reddit", "github", "all"], default="all")
    p_run.add_argument("--limit", type=int, default=None)
    p_run.set_defaults(func=cmd_run)

    p_export = sub.add_parser("export", help="Export extracted items to a markdown file for manual review")
    p_export.add_argument("--out", default="output/extraction_sample.md")
    p_export.add_argument("--limit", type=int, default=20)
    p_export.add_argument("--include-irrelevant", action="store_true")
    p_export.set_defaults(func=cmd_export)

    return parser


def main() -> None:
    parser = build_parser()
    args = parser.parse_args()
    logging.basicConfig(
        level=logging.DEBUG if args.verbose else logging.INFO,
        format="%(asctime)s %(levelname)s %(name)s: %(message)s",
    )
    args.func(args)


if __name__ == "__main__":
    main()
