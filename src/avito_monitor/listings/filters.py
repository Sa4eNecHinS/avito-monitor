import re

from ..config import FilterConfig
from .models import ListingDetails


def parse_power(value: str | None) -> int | None:
    if not value:
        return None

    match = re.fullmatch(
        r"([0-9]+)\s*(?:Вт|W)",
        value.strip(),
        flags=re.IGNORECASE,
    )

    if match is None:
        return None

    return int(match.group(1))


def get_rejection_reasons(
    details: ListingDetails,
    config: FilterConfig,
    price_max: int | None,
) -> list[str]:

    reasons: list[str] = []

    power = parse_power(details.params.get("Мощность"))

    if power is not None and power < config.min_power_w:
        reasons.append("POWER_TOO_LOW")

    if (
        price_max is not None
        and details.price is not None
        and details.price > price_max
    ):
        reasons.append("PRICE_TOO_HIGH")

    return reasons
