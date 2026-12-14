"""Validated listing summaries and details."""

from pydantic import BaseModel, Field, field_validator


class Listing(BaseModel):
    id: str
    title: str
    url: str
    price: int | None = Field(ge=0)
    date: str
    is_reserved: bool
    has_delivery: bool

    @field_validator("price", mode="before")
    @classmethod
    def normalize_price(cls, value):
        return parse_price(value)


class ListingDetails(BaseModel):
    price: int | None = Field(ge=0)
    description: str
    address: str
    params: dict[str, str]
    images: list[str]
    seller: dict[str, str]

    @field_validator("price", mode="before")
    @classmethod
    def normalize_price(cls, value):
        return parse_price(value)

    @field_validator("params", mode="before")
    @classmethod
    def normalize_params(cls, value):
        if isinstance(value, dict):
            return value

        if not isinstance(value, list):
            raise ValueError("Expected a list of parameters")

        params = {}

        for item in value:
            if not isinstance(item, str):
                raise ValueError("Expected a parameter string")

            key, separator, val = item.partition(":")

            if not separator or not key.strip():
                raise ValueError(f"Invalid parameter: {item}")

            key = key.strip()

            if key in params:
                raise ValueError(f"Duplicate parameter: {key}")

            params[key] = val.strip()

        return params


def parse_price(value: object) -> int | None:
    if value is None:
        return None

    if type(value) is int:
        return value

    if not isinstance(value, str):
        raise ValueError("Expected a price string or integer")

    value = "".join(value.split())

    if not value:
        return None

    if not value.endswith("₽"):
        raise ValueError(f"Invalid price: {value}")

    return int(value.removesuffix("₽"))
