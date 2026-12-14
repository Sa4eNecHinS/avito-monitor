import argparse
import asyncio
import json
import sqlite3
import sys

from collections import Counter
from contextlib import closing
from pathlib import Path
from time import perf_counter

from pydantic import ValidationError

if __name__ == "__main__" and not __package__:
    # Keep direct execution from a checkout working without a package install.
    sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from avito_monitor.adapters.export import export_candidates
from avito_monitor.adapters.mcp_client import AvitoMCPClient, connect_mcp
from avito_monitor.adapters.storage import (
    get_latest_version,
    get_product_research,
    init_db,
    save_listing,
    save_listing_evaluation,
    save_product_research,
)
from avito_monitor.analysis.models import AnalysisBatch
from avito_monitor.config import SearchConfig, load_config
from avito_monitor.enrichment import enrich_listings
from avito_monitor.listings.models import Listing


DB_PATH = Path("data/avito.db")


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

        print(f"\nQuery: {query}", file=sys.stderr)
        print(f"Search latency: {elapsed:.2f}s", file=sys.stderr)
        print(f"Found: {len(data['items'])}", file=sys.stderr)

        listings = [Listing.model_validate(item) for item in data["items"]]

        total_found += len(listings)

        for listing in listings:
            if listing.id in unique_listings:
                duplicates += 1
                continue

            unique_listings[listing.id] = listing

    print(f"\nTotal found: {total_found}", file=sys.stderr)
    print(f"Duplicates: {duplicates}", file=sys.stderr)
    print(f"Unique listings: {len(unique_listings)}", file=sys.stderr)

    return unique_listings


def persist_listings(
    db: sqlite3.Connection,
    listings: dict[str, Listing],
) -> tuple[Counter[str], dict[str, int]]:

    stats: Counter[str] = Counter()
    versions: dict[str, int] = {}

    with db:
        for listing in listings.values():
            status = save_listing(db, listing)
            stats[status] += 1
            row = get_latest_version(db, listing.id)
            assert row is not None  # The version was just saved or left unchanged.
            versions[listing.id] = row["version"]

    return stats, versions


async def main() -> None:
    config = load_config(Path("config.yaml"))

    async with connect_mcp(config.mcp) as client:
        listings = await collect_listings(client, config.search)

        with closing(init_db(DB_PATH)) as db:
            stats, listing_versions = persist_listings(db, listings)

            await enrich_listings(
                client,
                db,
                config.enrichment,
                config.filters,
                config.search.price_max,
            )

            candidates = export_candidates(
                db,
                listings,
                config.filters,
                config.search.price_max,
                listing_versions=listing_versions,
            )

    print("\nDatabase statistics:", file=sys.stderr)
    print(f"New: {stats['NEW']}", file=sys.stderr)
    print(f"Updated: {stats['UPDATED']}", file=sys.stderr)
    print(f"Unchanged: {stats['UNCHANGED']}", file=sys.stderr)
    print(json.dumps(candidates, ensure_ascii=False))


def run() -> int:
    parser = argparse.ArgumentParser(prog="avito-monitor")
    commands = parser.add_subparsers(dest="command")
    research = commands.add_parser("research", help="Read saved product research")
    research_commands = research.add_subparsers(required=True)
    research_get = research_commands.add_parser("get", help="Read research by product key")
    research_get.add_argument("product_key")
    analysis = commands.add_parser("analysis", help="Store LLM analysis results")
    analysis_commands = analysis.add_subparsers(required=True)
    analysis_commands.add_parser("save", help="Save an analysis batch from JSON on stdin")
    args = parser.parse_args()

    if args.command is None:
        asyncio.run(main())
        return 0

    try:
        if args.command == "research":
            result = None
            if DB_PATH.exists():
                with closing(init_db(DB_PATH)) as db:
                    result = get_product_research(db, args.product_key)
            print(result.model_dump_json() if result is not None else "null")
            return 0

        try:
            batch = AnalysisBatch.model_validate_json(sys.stdin.buffer.read())
        except ValidationError as error:
            print(error, file=sys.stderr)
            return 2

        with closing(init_db(DB_PATH)) as db, db:
            for research_item in batch.research:
                save_product_research(db, research_item)
            for evaluation in batch.evaluations:
                save_listing_evaluation(db, evaluation)
    except (sqlite3.Error, OverflowError, OSError, ValidationError) as error:
        print(f"Database error: {error}", file=sys.stderr)
        return 1

    print(json.dumps({
        "research_saved": len(batch.research),
        "evaluations_saved": len(batch.evaluations),
    }))
    return 0


if __name__ == "__main__":
    raise SystemExit(run())
