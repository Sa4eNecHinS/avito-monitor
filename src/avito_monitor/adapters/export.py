import sqlite3

from ..config import FilterConfig
from ..listings.filters import get_rejection_reasons
from ..listings.models import Listing
from .storage import get_latest_details, has_listing_evaluation


def export_candidates(
    db: sqlite3.Connection,
    listings: dict[str, Listing],
    config: FilterConfig,
    price_max: int | None,
    *,
    listing_versions: dict[str, int],
) -> list[dict]:
    candidates = []

    for listing in listings.values():
        versioned_details = get_latest_details(db, listing.id)

        if versioned_details is None:
            continue

        detail_version, details = versioned_details
        if details.price is None:
            details = details.model_copy(update={"price": listing.price})

        if get_rejection_reasons(details, config, price_max):
            continue

        listing_version = listing_versions[listing.id]
        if has_listing_evaluation(db, listing.id, listing_version, detail_version):
            continue

        candidates.append(
            {
                "id": listing.id,
                "listing_version": listing_version,
                "detail_version": detail_version,
                "title": listing.title,
                "price": details.price,
                "is_reserved": listing.is_reserved,
                "params": details.params,
                "description": details.description,
                "url": listing.url,
            }
        )

    return candidates
