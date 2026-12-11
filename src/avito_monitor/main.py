import asyncio
import sqlite3

from collections import Counter
from contextlib import closing
from datetime import datetime, UTC
from pathlib import Path
from time import perf_counter

from mcp import ClientSession, StdioServerParameters
from mcp.client.stdio import stdio_client

from config import load_config, SearchConfig, EnrichmentConfig
from mcp_client import AvitoMCPClient
from models import Listing, ListingDetails
from enrichment import get_enrichment_reason
from storage import (
    init_db,
    save_listing,
    get_enrichment_candidates,
    save_listing_details,
)


async def collect_listings(
    client: AvitoMCPClient,
    search: SearchConfig,
) -> dict[str, Listing]:

    unique_listings: dict[str, Listing] = {}
    total_found = 0
    duplicates = 0

    for query in search.queries:
        started = perf_counter()

        data = await client.search(
            query=query,
            location=search.location,
            price_min=search.price_min,
            price_max=search.price_max,
            sort=search.sort,
            limit=search.limit,
        )

        elapsed = perf_counter() - started

        print(f"\nQuery: {query}")
        print(f"Search latency: {elapsed:.2f}s")
        print(f"Found: {len(data['items'])}")

        listings = [Listing.model_validate(item) for item in data["items"]]

        total_found += len(listings)

        for listing in listings:
            if listing.id in unique_listings:
                duplicates += 1
                continue

            unique_listings[listing.id] = listing

    print(f"\nTotal found: {total_found}")
    print(f"Duplicates: {duplicates}")
    print(f"Unique listings: {len(unique_listings)}")

    return unique_listings


def persist_listings(
    db: sqlite3.Connection,
    listings: dict[str, Listing],
) -> Counter[str]:

    stats: Counter[str] = Counter()

    with db:
        for listing in listings.values():
            status = save_listing(db, listing)
            stats[status] += 1

    return stats


async def enrich_listings(
    client: AvitoMCPClient,
    db: sqlite3.Connection,
    config: EnrichmentConfig,
) -> None:

    now = datetime.now(UTC)
    candidates = get_enrichment_candidates(db)

    print("\nEnrichment candidates:")

    for row in candidates:
        reason = get_enrichment_reason(
            row,
            config,
            now,
        )

        if reason is None:
            continue

        print(row["id"], reason)

        attempted_at = datetime.now(UTC)

        data = await client.get_item_details(row["url"])

        details = ListingDetails.model_validate(data)

        with db:
            status = save_listing_details(
                db=db,
                listing_id=row["id"],
                listing_version=row["latest_version"],
                details=details,
                attempted_at=attempted_at,
            )

        print(f"Details status: {status}")

        break


async def main():
    config = load_config(Path("config.yaml"))

    server_params = StdioServerParameters(
        command=config.mcp.command,
        args=config.mcp.args,
        env=config.mcp.env,
    )

    async with stdio_client(server_params) as (read, write):
        async with ClientSession(read, write) as session:
            await session.initialize()

            client = AvitoMCPClient(session)

            listings = await collect_listings(
                client,
                config.search,
            )

            with closing(init_db(Path("data/avito.db"))) as db:
                stats = persist_listings(db, listings)

                await enrich_listings(
                    client,
                    db,
                    config.enrichment,
                )

    print("\nDatabase statistics:")
    print(f"New: {stats['NEW']}")
    print(f"Updated: {stats['UPDATED']}")
    print(f"Unchanged: {stats['UNCHANGED']}")


if __name__ == "__main__":
    asyncio.run(main())
