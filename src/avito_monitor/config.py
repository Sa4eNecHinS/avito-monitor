from pathlib import Path
from typing import Literal

import yaml
from pydantic import BaseModel, ConfigDict, Field


class MCPConfig(BaseModel):
    model_config = ConfigDict(extra="forbid")

    command: str
    args: list[str] = Field(default_factory=list)
    env: dict[str, str] = Field(default_factory=dict)


class SearchConfig(BaseModel):
    model_config = ConfigDict(extra="forbid")

    location: str = "all"
    price_min: int | None = Field(default=None, ge=0)
    price_max: int | None = Field(default=None, ge=0)
    sort: Literal["default", "price_asc", "price_desc", "date"] = "default"
    limit: int = Field(default=10, gt=0)
    queries: list[str] = Field(min_length=1)


class EnrichmentConfig(BaseModel):
    model_config = ConfigDict(extra="forbid")

    ttl_hours: int = Field(default=24, gt=0)
    retry_minutes: int = Field(default=30, gt=0)
    max_requests_per_run: int = Field(default=10, gt=0)


class FilterConfig(BaseModel):
    model_config = ConfigDict(extra="forbid")

    min_power_w: int = Field(gt=0)


class AppConfig(BaseModel):
    model_config = ConfigDict(extra="forbid")

    mcp: MCPConfig
    search: SearchConfig
    enrichment: EnrichmentConfig = Field(default_factory=EnrichmentConfig)
    filters: FilterConfig


def load_config(path: Path) -> AppConfig:
    with path.open(encoding="utf-8") as file:
        data = yaml.safe_load(file)

    return AppConfig.model_validate(data)


if __name__ == "__main__":
    config = load_config(Path("config.yaml"))
