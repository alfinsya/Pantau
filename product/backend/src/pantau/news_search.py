"""Authenticated, user-triggered public-news search preview; no persistence or scheduling."""

from typing import Literal
from uuid import UUID

from fastapi import APIRouter, Depends, Request
from pydantic import Field, field_validator
from sqlalchemy import Connection

from pantau.auth import connection, workspace_access
from pantau.news_collectors import CollectorError, search_news, serialize_candidates
from pantau.news_sentiment import SentimentUnavailable, analyze_headline
from pantau.projects import find_project
from pantau.schemas import Input

router = APIRouter(prefix="/v1")
Source = Literal["google_news", "gdelt", "hacker_news"]


def preview_insights(sources):
    insights = []
    for source in sources:
        if source["status"] != "completed":
            continue
        confirmed = [item for item in source["results"] if item["relevance"] == "confirmed"]
        if not confirmed:
            continue
        analyzed = [item for item in confirmed if item.get("sentiment_status") == "ready"]
        dates = sorted(item["published_at"] for item in confirmed if item.get("published_at"))
        insights.append(
            {
                "source": source["source"],
                "matched_text_count": len(confirmed),
                "candidate_count": len(source["results"]) - len(confirmed),
                "analyzed_count": len(analyzed),
                "sentiment_counts": {
                    label: sum(item["sentiment"]["label"] == label for item in analyzed)
                    for label in ("positive", "neutral", "negative", "unknown")
                },
                "earliest_published_at": dates[0] if dates else None,
                "latest_published_at": dates[-1] if dates else None,
                "evidence": [{"title": item["title"], "url": item["url"]} for item in confirmed[:3]],
            }
        )
    return insights


class NewsSearch(Input):
    keyword: str = Field(min_length=1, max_length=100)
    aliases: list[str] = Field(default_factory=list, max_length=20)
    excluded: list[str] = Field(default_factory=list, max_length=20)
    sources: list[Source] = Field(min_length=1, max_length=3)
    analyze_sentiment: bool = False

    @field_validator("keyword")
    @classmethod
    def valid_keyword(cls, value):
        value = value.strip()
        if not value or any(ord(c) < 32 for c in value) or not any(c.isalnum() for c in value):
            raise ValueError("Kata kunci tidak valid.")
        return value

    @field_validator("aliases", "excluded")
    @classmethod
    def valid_terms(cls, values):
        values = [value.strip() for value in values]
        if any(not value or len(value) > 100 or any(ord(c) < 32 for c in value) for value in values):
            raise ValueError("Istilah tidak valid.")
        return values

    @field_validator("sources")
    @classmethod
    def unique_sources(cls, values):
        if len(values) != len(set(values)):
            raise ValueError("Sumber tidak boleh duplikat.")
        return values


@router.post("/projects/{project_id}/news-search", summary="Cari berita publik tanpa menyimpan")
def news_search(
    project_id: UUID,
    body: NewsSearch,
    request: Request,
    conn: Connection = Depends(connection, scope="function"),
):
    project = find_project(conn, project_id)
    workspace_access(request, conn, project["workspace_id"])
    sources = []
    analyzed = 0
    for source in body.sources:
        try:
            items = search_news(source, body.keyword, body.aliases, body.excluded)
            results = serialize_candidates(items)
            if body.analyze_sentiment:
                for item in results:
                    if item["relevance"] != "confirmed":
                        item["sentiment_status"] = "not_relevant"
                    elif analyzed >= 25:
                        item["sentiment_status"] = "limit_reached"
                    else:
                        analyzed += 1
                        try:
                            item["sentiment"] = analyze_headline(item["title"], item["text_basis"])
                            item["sentiment_status"] = "ready"
                        except SentimentUnavailable as exc:
                            item["sentiment_status"] = "unavailable"
                            item["sentiment_error_code"] = str(exc)
            sources.append({"source": source, "status": "completed", "results": results})
        except CollectorError as exc:
            sources.append(
                {
                    "source": source,
                    "status": (
                        "rate_limited"
                        if exc.code == "RATE_LIMITED"
                        else "policy_blocked"
                        if exc.code == "SOURCE_POLICY_BLOCKED"
                        else "failed"
                    ),
                    "error_code": exc.code,
                    "results": [],
                }
            )
    return {
        "sources": sources,
        "insights": preview_insights(sources),
        "persisted": False,
        "scheduled": False,
        "coverage_note": "Pratinjau judul berita, bukan cakupan seluruh internet atau media sosial.",
    }
