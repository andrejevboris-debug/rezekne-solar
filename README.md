# Niche Radar (MVP)

Finds recurring technical workarounds and unmet software jobs in niche
professional domains — starting with LiDAR / point clouds / geospatial — by
mining Reddit and GitHub, extracting structured problem statements with an
LLM, and (in later phases) clustering + rule-based scoring to surface a
handful of micro-product candidates worth testing.

This repo currently implements only the first two pipeline stages —
**Collect** and **Extract** — by design: the plan is to validate that these
two steps produce real, usable problem statements before investing in
clustering and scoring on top of noisy input. See "Current scope" below.

> Note: `index.html` at the repo root is an unrelated pre-existing file (a
> Rēzekne solar-radiation widget) and is not part of this project.

## Pipeline

1. **Collect** (implemented) — pull raw posts/issues from Reddit and GitHub
   for configured subreddits/repos and keywords, store as `raw_posts`.
2. **Extract** (implemented) — one LLM call per raw post, extracting
   `problem` / `workaround` / `desired_outcome` / `mentioned_software` as
   strict structured output. The LLM only extracts here — it does not score
   or judge.
3. **Cluster** (not yet) — group semantically similar `problem` statements
   with embeddings. See "Clustering approach" below for the planned method.
4. **Score** (not yet) — rule-based (no LLM) scoring per cluster.
5. **Synthesize card** (not yet) — LLM writes a readable card for top
   clusters.
6. **Output** (not yet) — top-3 cards per run.

## Setup

```bash
python3.11 -m venv .venv
source .venv/bin/activate
pip install -e .

cp .env.example .env
# Fill in REDDIT_CLIENT_ID/SECRET/USER_AGENT, GITHUB_TOKEN, ANTHROPIC_API_KEY,
# and NICHE_RADAR_HASH_SALT (see .env.example for how to generate the salt).
```

Edit `config/sources.yaml` to change subreddits, GitHub repos, keyword
filters, or lookback windows — no code changes needed.

## Usage

```bash
# Collect raw posts/issues into niche_radar.db
niche-radar collect

# Run LLM extraction on everything not yet processed
niche-radar extract --limit 20

# Both in one go
niche-radar run --limit 20

# Dump extracted items to a markdown file for manual review
niche-radar export --out output/extraction_sample.md --limit 20
```

Every command is idempotent: `collect` uses `INSERT OR IGNORE` on the raw
post's stable id (`reddit:<id>` / `github:<owner>/<repo>#<n>`), and `extract`
only processes raw posts that don't yet have an `extracted_items` row — so
re-running `niche-radar run` on a schedule later will only do incremental
work.

## Data model

SQLite file `niche_radar.db` (path configurable via `--db`). Full schema in
`niche_radar/db.py`. Populated so far: `raw_posts`, `extracted_items`. The
`clusters` / `cluster_members` / `cluster_scores` / `cards` tables are
created up front (per the target design) but stay empty until the Cluster
step is built.

`extracted_items.is_relevant` is a deliberate addition beyond the original
brief's DDL: instead of a separate "was this post processed" marker, every
raw post gets exactly one `extracted_items` row, with `is_relevant = 0` for
posts that turned out to be announcements/off-topic/resolved-trivially. That
single flag is both the extraction result and the idempotency marker.

## Design decisions / simplifications made for this MVP

- **GitHub Discussions are not collected**, only Issues (via REST). The
  Discussions API is GraphQL-only and adds real complexity; none of the
  three seed repos (PDAL, CloudCompare, IfcOpenShell) lean heavily on
  Discussions for problem reports, so Issues is the higher-signal source to
  start with. Straightforward to add later as a second GitHub collector.
- **Issue comments** are only fetched for issues that already matched the
  keyword filter on title+body (not for every issue in a repo's history) —
  keeps API usage proportional to relevant volume, not total repo activity.
- **Reddit comments**: up to 6 top-scoring comments per submission are
  folded into `raw_text`, since workarounds are frequently posted as replies
  rather than in the submission body.
- **Anonymization**: `author_hash = HMAC-SHA256(salt, username)[:16]`. Same
  author → same hash across posts/sources (needed for `pain_frequency` /
  `cross_source_recurrence` scoring later); the pepper (`NICHE_RADAR_HASH_SALT`)
  keeps it from being trivially reversed by brute-forcing usernames.
- **Extraction uses tool calling with `strict: true`**, not free-form JSON
  parsing — guarantees the LLM output always matches the schema.

## Clustering approach (planned, not yet implemented)

For the Cluster step, recommendation: **sentence-transformers, local,
`all-MiniLM-L6-v2`** (384-dim) over Anthropic/OpenAI hosted embeddings.

Reasoning: at MVP scale (hundreds, not millions, of extracted problem
statements per run) embedding quality differences between a good local model
and a hosted one rarely change which problems end up in the same cluster —
these are short, fairly literal technical statements, not nuanced prose. A
local model is free, has no rate limits, runs offline, and removes a network
dependency from a step that will run repeatedly during tuning. Revisit with
hosted embeddings only if manual review of clusters shows local embeddings
genuinely conflating distinct problems.

Similarity threshold: start at **cosine ≥ 0.72** for putting two `problem`
statements in the same cluster. Reasoning: with MiniLM, ~0.6 tends to merge
related-but-distinct problems (e.g. "slow point cloud export" and "point
cloud import crashes"), while ~0.85 tends to fragment near-duplicate
phrasings of the same problem into separate clusters. 0.72 is a starting
point to calibrate against the first real batch of extracted problems, not a
final answer — plan to eyeball 15-20 cluster pairs at that threshold before
locking it in.

## Explicitly out of scope for this phase

- No DataForSEO / SERP scraping / paid keyword tools.
- No cron/scheduling — manual CLI runs only.
- No clustering, scoring, or card synthesis yet — stopping here deliberately
  to validate Collect+Extract quality on real data first.
