import sqlite3
import sys

from collections import Counter
from datetime import datetime, timedelta, UTC
from json import JSONDecodeError
from time import perf_counter
from typing import Literal

from mcp.shared.exceptions import MCPError
from pydantic import ValidationError

from .adapters.mcp_client import AvitoMCPClient
from .adapters.storage import (
    get_enrichment_candidates,
    mark_enrichment_failure,
    save_listing_details,
)
from .config import EnrichmentConfig, FilterConfig
from .listings.filters import get_rejection_reasons
from .listings.models import ListingDetails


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


async def enrich_listings(
    client: AvitoMCPClient,
    db: sqlite3.Connection,
    config: EnrichmentConfig,
    filters: FilterConfig,
    price_max: int | None,
) -> None:

    now = datetime.now(UTC)
    candidates = get_enrichment_candidates(db)

    attempts = 0
    stats: Counter[str] = Counter()

    print("\nEnrichment candidates:", file=sys.stderr)

    for row in candidates:
        if attempts >= config.max_requests_per_run:
            break

        reason = get_enrichment_reason(row, config, now)

        if reason is None:
            continue

        attempts += 1

        print(f"[{attempts}/{config.max_requests_per_run}] {row['id']} {reason}", file=sys.stderr)

        attempted_at = datetime.now(UTC)
        started = perf_counter()

        try:
            data = await client.get_item_details(row["url"])
            details = ListingDetails.model_validate(data)

        except MCPError as error:
            with db:
                mark_enrichment_failure(
                    db,
                    row["id"],
                    attempted_at,
                    str(error),
                )

            print(f"MCP error: {error}", file=sys.stderr)
            raise

        except (RuntimeError, ValidationError, JSONDecodeError) as error:
            with db:
                mark_enrichment_failure(
                    db,
                    row["id"],
                    attempted_at,
                    str(error),
                )

            stats["FAILED"] += 1

            print(f"Enrichment failed: {error}", file=sys.stderr)
            continue

        with db:
            status = save_listing_details(
                db=db,
                listing_id=row["id"],
                listing_version=row["latest_version"],
                details=details,
                attempted_at=attempted_at,
            )

            reasons = get_rejection_reasons(
                details,
                filters,
                price_max,
            )

            if reasons:
                print(f"Rejected: {', '.join(reasons)}", file=sys.stderr)
            else:
                print("Candidate accepted", file=sys.stderr)

        stats[status] += 1

        elapsed = perf_counter() - started

        print(f"Details status: {status}", file=sys.stderr)
        print(f"Enrichment latency: {elapsed:.2f}s", file=sys.stderr)

    print("\nEnrichment statistics:", file=sys.stderr)
    print(f"Attempts: {attempts}", file=sys.stderr)
    print(f"New: {stats['NEW']}", file=sys.stderr)
    print(f"Updated: {stats['UPDATED']}", file=sys.stderr)
    print(f"Unchanged: {stats['UNCHANGED']}", file=sys.stderr)
    print(f"Failed: {stats['FAILED']}", file=sys.stderr)
