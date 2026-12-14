import sqlite3
import json
from pathlib import Path
from datetime import datetime, UTC, timezone
from typing import Literal

from ..analysis.models import ListingEvaluation, ProductResearch
from ..listings.models import Listing, ListingDetails


SCHEMA = """
CREATE TABLE IF NOT EXISTS listings (
    id TEXT PRIMARY KEY NOT NULL,
    url TEXT NOT NULL,
    first_seen_at TEXT NOT NULL,
    last_seen_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS listing_versions (
    listing_id TEXT NOT NULL,
    version INTEGER NOT NULL,
    observed_at TEXT NOT NULL,

    title TEXT NOT NULL,
    price INTEGER CHECK (price >= 0),
    is_reserved INTEGER NOT NULL,
    has_delivery INTEGER NOT NULL,

    PRIMARY KEY (listing_id, version),

    FOREIGN KEY (listing_id)
        REFERENCES listings(id)
);

CREATE TABLE IF NOT EXISTS listing_detail_versions (
    listing_id TEXT NOT NULL,
    version INTEGER NOT NULL,
    observed_at TEXT NOT NULL,

    price INTEGER CHECK (price >= 0),
    description TEXT NOT NULL,
    address TEXT NOT NULL,
    params TEXT NOT NULL,
    images TEXT NOT NULL,
    seller TEXT NOT NULL,

    PRIMARY KEY (listing_id, version),

    FOREIGN KEY (listing_id)
        REFERENCES listings(id)
);

CREATE TABLE IF NOT EXISTS enrichment_state (
    listing_id TEXT PRIMARY KEY NOT NULL,

    last_attempt_at TEXT,
    last_success_at TEXT,
    enriched_listing_version INTEGER,

    consecutive_failures INTEGER NOT NULL DEFAULT 0,
    last_error TEXT,

    FOREIGN KEY (listing_id)
        REFERENCES listings(id),

    FOREIGN KEY (listing_id, enriched_listing_version)
        REFERENCES listing_versions(listing_id, version)
);

CREATE TABLE IF NOT EXISTS product_research (
    product_key TEXT PRIMARY KEY,
    research_json TEXT NOT NULL,
    updated_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS listing_evaluations (
    listing_id TEXT NOT NULL,
    listing_version INTEGER NOT NULL,
    detail_version INTEGER NOT NULL,

    product_key TEXT,
    evaluation_json TEXT NOT NULL,
    evaluated_at TEXT NOT NULL,

    PRIMARY KEY (
        listing_id,
        listing_version,
        detail_version
    ),

    FOREIGN KEY (listing_id, listing_version)
        REFERENCES listing_versions(listing_id, version),

    FOREIGN KEY (listing_id, detail_version)
        REFERENCES listing_detail_versions(listing_id, version),

    FOREIGN KEY (product_key)
        REFERENCES product_research(product_key)
);
"""


def get_latest_version(
    db: sqlite3.Connection,
    listing_id: str,
) -> sqlite3.Row | None:
    return db.execute(
        """
        SELECT *
        FROM listing_versions
        WHERE listing_id = ?
        ORDER BY version DESC
        LIMIT 1
        """,
        (listing_id,),
    ).fetchone()


def save_listing(
    db: sqlite3.Connection,
    listing: Listing,
) -> Literal["NEW", "UPDATED", "UNCHANGED"]:

    now = datetime.now(UTC).isoformat()

    previous = get_latest_version(db, listing.id)

    price = listing.price

    if previous is None:
        db.execute(
            """
            INSERT INTO listings (
                id, url, first_seen_at, last_seen_at
            )
            VALUES (?, ?, ?, ?)
            """,
            (listing.id, listing.url, now, now),
        )

        version = 1
        status = "NEW"

    else:
        db.execute(
            """
            UPDATE listings
            SET url = ?, last_seen_at = ?
            WHERE id = ?
            """,
            (listing.url, now, listing.id),
        )

        if price is None:
            price = previous["price"]

        if (
            listing.title == previous["title"]
            and price == previous["price"]
            and listing.is_reserved == previous["is_reserved"]
            and listing.has_delivery == previous["has_delivery"]
        ):
            return "UNCHANGED"

        version = previous["version"] + 1
        status = "UPDATED"

    db.execute(
        """
        INSERT INTO listing_versions (
            listing_id,
            version,
            observed_at,
            title,
            price,
            is_reserved,
            has_delivery
        )
        VALUES (?, ?, ?, ?, ?, ?, ?)
        """,
        (
            listing.id,
            version,
            now,
            listing.title,
            price,
            listing.is_reserved,
            listing.has_delivery,
        ),
    )

    return status


def get_enrichment_candidates(
    db: sqlite3.Connection,
) -> list[sqlite3.Row]:

    return db.execute(
        """
        SELECT
            l.id,
            l.url,
            l.last_seen_at,
            v.version AS latest_version,
            e.last_attempt_at,
            e.last_success_at,
            e.enriched_listing_version,
            e.consecutive_failures

        FROM listings AS l

        JOIN listing_versions AS v
            ON v.listing_id = l.id
            AND v.version = (
                SELECT MAX(version)
                FROM listing_versions
                WHERE listing_id = l.id
            )

        LEFT JOIN enrichment_state AS e
            ON e.listing_id = l.id
        """
    ).fetchall()


def get_latest_detail_version(
    db: sqlite3.Connection,
    listing_id: str,
) -> sqlite3.Row | None:
    return db.execute(
        """
        SELECT *
        FROM listing_detail_versions
        WHERE listing_id = ?
        ORDER BY version DESC
        LIMIT 1
        """,
        (listing_id,),
    ).fetchone()


def get_latest_details(
    db: sqlite3.Connection,
    listing_id: str,
) -> tuple[int, ListingDetails] | None:
    row = get_latest_detail_version(db, listing_id)

    if row is None:
        return None

    return row["version"], ListingDetails(
        price=row["price"],
        description=row["description"],
        address=row["address"],
        params=json.loads(row["params"]),
        images=json.loads(row["images"]),
        seller=json.loads(row["seller"]),
    )


def mark_enrichment_success(
    db: sqlite3.Connection,
    listing_id: str,
    listing_version: int,
    attempted_at: datetime,
    completed_at: datetime,
) -> None:

    db.execute(
        """
        INSERT INTO enrichment_state (
            listing_id,
            last_attempt_at,
            last_success_at,
            enriched_listing_version,
            consecutive_failures,
            last_error
        )
        VALUES (?, ?, ?, ?, 0, NULL)

        ON CONFLICT(listing_id) DO UPDATE SET
            last_attempt_at = excluded.last_attempt_at,
            last_success_at = excluded.last_success_at,
            enriched_listing_version =
                excluded.enriched_listing_version,
            consecutive_failures = 0,
            last_error = NULL
        """,
        (
            listing_id,
            attempted_at.isoformat(),
            completed_at.isoformat(),
            listing_version,
        ),
    )


def save_listing_details(
    db: sqlite3.Connection,
    listing_id: str,
    listing_version: int,
    details: ListingDetails,
    attempted_at: datetime,
) -> Literal["NEW", "UPDATED", "UNCHANGED"]:

    now = datetime.now(UTC)

    previous = get_latest_detail_version(db, listing_id)

    price = details.price

    if previous is None:
        version = 1
        status = "NEW"

    else:
        if price is None:
            price = previous["price"]

        changed = (
            price != previous["price"]
            or details.description != previous["description"]
            or details.address != previous["address"]
            or details.params != json.loads(previous["params"])
        )

        if changed:
            version = previous["version"] + 1
            status = "UPDATED"
        else:
            status = "UNCHANGED"

    if status != "UNCHANGED":
        db.execute(
            """
            INSERT INTO listing_detail_versions (
                listing_id,
                version,
                observed_at,
                price,
                description,
                address,
                params,
                images,
                seller
            )
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                listing_id,
                version,
                now.isoformat(),
                price,
                details.description,
                details.address,
                json.dumps(
                    details.params,
                    ensure_ascii=False,
                ),
                json.dumps(
                    details.images,
                    ensure_ascii=False,
                ),
                json.dumps(
                    details.seller,
                    ensure_ascii=False,
                ),
            ),
        )

    mark_enrichment_success(
        db,
        listing_id,
        listing_version,
        attempted_at,
        now,
    )

    return status


def mark_enrichment_failure(
    db: sqlite3.Connection,
    listing_id: str,
    attempted_at: datetime,
    error: str,
) -> None:

    db.execute(
        """
        INSERT INTO enrichment_state (
            listing_id,
            last_attempt_at,
            consecutive_failures,
            last_error
        )
        VALUES (?, ?, 1, ?)

        ON CONFLICT(listing_id) DO UPDATE SET
            last_attempt_at = excluded.last_attempt_at,
            consecutive_failures =
                enrichment_state.consecutive_failures + 1,
            last_error = excluded.last_error
        """,
        (
            listing_id,
            attempted_at.isoformat(),
            error,
        ),
    )


def save_product_research(
    db: sqlite3.Connection,
    research: ProductResearch,
) -> None:
    db.execute(
        """
        INSERT INTO product_research (
            product_key,
            research_json,
            updated_at
        )
        VALUES (?, ?, ?)
        ON CONFLICT(product_key) DO UPDATE SET
            research_json = excluded.research_json,
            updated_at = excluded.updated_at
        """,
        (
            research.product_key,
            research.model_dump_json(),
            datetime.now(timezone.utc).isoformat(),
        ),
    )


def get_product_research(
    db: sqlite3.Connection,
    product_key: str,
) -> ProductResearch | None:
    row = db.execute(
        """
        SELECT research_json
        FROM product_research
        WHERE product_key = ?
        """,
        (product_key,),
    ).fetchone()

    if row is None:
        return None

    return ProductResearch.model_validate_json(row[0])


def save_listing_evaluation(
    db: sqlite3.Connection,
    evaluation: ListingEvaluation,
) -> None:
    db.execute(
        """
        INSERT INTO listing_evaluations (
            listing_id,
            listing_version,
            detail_version,
            product_key,
            evaluation_json,
            evaluated_at
        )
        VALUES (?, ?, ?, ?, ?, ?)

        ON CONFLICT(
            listing_id,
            listing_version,
            detail_version
        ) DO UPDATE SET
            product_key = excluded.product_key,
            evaluation_json = excluded.evaluation_json,
            evaluated_at = excluded.evaluated_at
        """,
        (
            evaluation.listing_id,
            evaluation.listing_version,
            evaluation.detail_version,
            evaluation.product_key,
            evaluation.model_dump_json(),
            datetime.now(timezone.utc).isoformat(),
        ),
    )


def get_listing_evaluation(
    db: sqlite3.Connection,
    listing_id: str,
    listing_version: int,
    detail_version: int,
) -> ListingEvaluation | None:
    row = db.execute(
        """
        SELECT evaluation_json
        FROM listing_evaluations
        WHERE listing_id = ?
          AND listing_version = ?
          AND detail_version = ?
        """,
        (
            listing_id,
            listing_version,
            detail_version,
        ),
    ).fetchone()

    if row is None:
        return None

    return ListingEvaluation.model_validate_json(row[0])


def has_listing_evaluation(
    db: sqlite3.Connection,
    listing_id: str,
    listing_version: int,
    detail_version: int,
) -> bool:
    return db.execute(
        """
        SELECT 1
        FROM listing_evaluations
        WHERE listing_id = ?
          AND listing_version = ?
          AND detail_version = ?
        """,
        (listing_id, listing_version, detail_version),
    ).fetchone() is not None


def init_db(path: Path) -> sqlite3.Connection:
    connection = sqlite3.connect(path)

    connection.row_factory = sqlite3.Row
    connection.execute("PRAGMA foreign_keys = ON")
    connection.executescript(SCHEMA)

    return connection
