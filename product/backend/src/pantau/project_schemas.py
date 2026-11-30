import unicodedata
from datetime import datetime
from functools import lru_cache
from typing import Literal
from uuid import UUID
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError, available_timezones

from pydantic import BaseModel, Field, field_validator, model_validator
from pydantic_core import PydanticCustomError

from pantau.matching import canonical_term, tokens
from pantau.schemas import Input

MatchMode = Literal["literal_tokens", "confirmed_assignment"]


def clean_name(value: str) -> str:
    value = value.strip()
    if not value or len(value) > 100 or any(unicodedata.category(c) == "Cc" for c in value):
        raise PydanticCustomError("pantau_name", "Nama wajib berisi 1–100 karakter tanpa karakter kontrol.")
    if not any(unicodedata.category(c)[0] in {"L", "N"} for c in value):
        raise PydanticCustomError("pantau_name", "Nama wajib mengandung huruf atau angka.")
    return value


@lru_cache
def timezones() -> list[str]:
    return sorted(available_timezones())


class ProjectSettings(Input):
    project_type: Literal[
        "Brand Monitoring",
        "Political Analytics",
        "Social Media Analytics",
        "Business Analytics",
        "Customer Analytics",
        "Market Analytics",
        "Financial Analytics",
        "Predictive Analytics",
        "Custom Analytics",
    ] = "Custom Analytics"
    description: str = Field("", max_length=2000)
    business_objective: str = Field("", max_length=2000)
    analysis_objective: str = Field("", max_length=2000)
    keywords: list[str] = Field(default_factory=list, max_length=30)
    include_keywords: list[str] = Field(default_factory=list, max_length=30)
    exclude_keywords: list[str] = Field(default_factory=list, max_length=30)
    language: Literal["id", "en", "all"] = "id"
    date_from: str | None = Field(None, max_length=10)
    date_to: str | None = Field(None, max_length=10)
    selected_sources: list[UUID] = Field(default_factory=list, max_length=20)

    @model_validator(mode="after")
    def valid_settings(self):
        from datetime import date

        self.keywords = [k.strip() for k in self.keywords if k.strip()]
        self.include_keywords = [k.strip() for k in self.include_keywords if k.strip()]
        self.exclude_keywords = [k.strip() for k in self.exclude_keywords if k.strip()]
        try:
            start = date.fromisoformat(self.date_from) if self.date_from else None
            end = date.fromisoformat(self.date_to) if self.date_to else None
            if start and end and start > end:
                raise ValueError
            if any(
                not k.strip() or len(k) > 100
                for k in self.keywords + self.include_keywords + self.exclude_keywords
            ):
                raise ValueError
            if len(set(self.selected_sources)) != len(self.selected_sources):
                raise ValueError
        except ValueError:
            raise ValueError("Invalid project settings") from None
        return self


class ProjectFields(Input):
    name: str = Field(max_length=100)
    timezone: str = Field(default="Asia/Jakarta", max_length=100)

    _name = field_validator("name")(clean_name)

    @field_validator("timezone")
    @classmethod
    def valid_timezone(cls, value: str):
        value = value.strip()
        try:
            if value not in timezones():
                raise ValueError
            ZoneInfo(value)
        except (ValueError, ZoneInfoNotFoundError):
            raise PydanticCustomError(
                "pantau_timezone", "Gunakan timezone IANA yang valid, seperti Asia/Jakarta."
            )
        return value


class ProjectCreate(ProjectFields):
    workspace_id: UUID
    settings: ProjectSettings = Field(default_factory=ProjectSettings)


class ProjectUpdate(ProjectFields):
    expected_version: int = Field(ge=1, strict=True)
    # PUT requires an explicit timezone, so omission cannot silently reset a saved project.
    timezone: str = Field(max_length=100)
    settings: ProjectSettings | None = None


class ProjectOut(BaseModel):
    id: UUID
    workspace_id: UUID
    name: str
    timezone: str
    version: int
    created_at: datetime
    updated_at: datetime
    settings: dict = Field(default_factory=dict)
    archived_at: datetime | None = None


class BrandFields(Input):
    name: str = Field(max_length=100)
    aliases: list[str] = Field(default_factory=list, max_length=50)
    match_mode: MatchMode = "literal_tokens"

    _name = field_validator("name")(clean_name)

    @field_validator("aliases")
    @classmethod
    def valid_aliases(cls, value: list[str]):
        return [clean_name(alias) for alias in value]

    @model_validator(mode="after")
    def unique_terms(self):
        terms = [canonical_term(self.name)] + [canonical_term(alias) for alias in self.aliases]
        if len(set(terms)) != len(terms):
            raise PydanticCustomError(
                "pantau_alias_duplicate",
                "Alias duplikat setelah normalisasi Unicode/casefold, atau sama dengan nama brand.",
            )
        # The matcher treats punctuation as token separators; reject equivalent token sequences too.
        sequences = [tuple(tokens(term)) for term in terms]
        if len(set(sequences)) != len(sequences):
            raise PydanticCustomError(
                "pantau_alias_equivalent",
                "Ada alias dengan urutan token yang sama. Gunakan alias yang berbeda.",
            )
        return self


class BrandUpdate(BrandFields):
    expected_version: int = Field(ge=1, strict=True)
    aliases: list[str] = Field(max_length=50)
    match_mode: MatchMode


class RuleOut(BaseModel):
    workspace_id: UUID
    project_id: UUID
    brand_id: UUID
    version: int
    brand_name: str
    aliases: list[str]
    match_mode: MatchMode
    normalized_terms: list[str]
    tokenized_terms: list[list[str]]
    normalizer_version: str
    tokenizer_version: str
    unicode_version: str
    created_by: UUID
    created_at: datetime


class BrandOut(BaseModel):
    id: UUID
    workspace_id: UUID
    project_id: UUID
    name: str
    current_rule_version: int
    created_at: datetime
    updated_at: datetime
    current_rule: RuleOut
