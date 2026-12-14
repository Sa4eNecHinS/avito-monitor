from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, HttpUrl


class ResearchSource(BaseModel):
    model_config = ConfigDict(extra="forbid")

    url: HttpUrl
    finding: str


class ProductResearch(BaseModel):
    model_config = ConfigDict(extra="forbid")

    product_key: str = Field(min_length=1)
    summary: str
    strengths: list[str] = Field(default_factory=list)
    weaknesses: list[str] = Field(default_factory=list)
    known_issues: list[str] = Field(default_factory=list)
    sources: list[ResearchSource] = Field(default_factory=list)


class ListingEvaluation(BaseModel):
    model_config = ConfigDict(extra="forbid")

    listing_id: str = Field(min_length=1)
    listing_version: int = Field(gt=0, strict=True)
    detail_version: int = Field(gt=0, strict=True)
    product_key: str | None = Field(default=None, min_length=1)

    decision: Literal["recommend", "clarify", "reject"]
    reason: str
    risks: list[str] = Field(default_factory=list)
    questions: list[str] = Field(default_factory=list)


class AnalysisBatch(BaseModel):
    model_config = ConfigDict(extra="forbid", hide_input_in_errors=True)

    research: list[ProductResearch]
    evaluations: list[ListingEvaluation]
