import sqlite3

from datetime import datetime, timedelta, UTC
from typing import Literal

from config import EnrichmentConfig


EnrichmentReason = Literal[
    "NEVER_ENRICHED",
    "VERSION_CHANGED",
    "TTL_EXPIRED",
    "RETRY",
]


def get_enrichment_reason(
    row: sqlite3.Row,
    config: EnrichmentConfig,
    now: datetime,
) -> EnrichmentReason | None:

    if row["consecutive_failures"]:
        last_attempt = datetime.fromisoformat(row["last_attempt_at"])

        retry_after = last_attempt + timedelta(minutes=config.retry_minutes)

        if now < retry_after:
            return None

        return "RETRY"

    if row["last_success_at"] is None:
        return "NEVER_ENRICHED"

    if row["latest_version"] > row["enriched_listing_version"]:
        return "VERSION_CHANGED"

    last_success = datetime.fromisoformat(row["last_success_at"])

    expires_at = last_success + timedelta(hours=config.ttl_hours)

    if now >= expires_at:
        return "TTL_EXPIRED"

    return None
