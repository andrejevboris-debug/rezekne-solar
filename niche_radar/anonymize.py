from __future__ import annotations

import hashlib
import hmac


def hash_author(author: str | None, salt: str, *, fallback_seed: str) -> str:
    """Deterministically pseudonymize an author identifier.

    Same author -> same hash across posts and sources (needed for
    pain_frequency / cross_source_recurrence scoring later), but the raw
    username is never stored. Deleted/missing authors get a hash derived
    from fallback_seed (e.g. the raw post id) instead of a shared constant,
    so they don't all collapse into one fake "author".
    """
    key = salt.encode("utf-8")
    msg = (author if author else f"__deleted__:{fallback_seed}").encode("utf-8")
    return hmac.new(key, msg, hashlib.sha256).hexdigest()[:16]
