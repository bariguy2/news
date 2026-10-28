"""Article and category API routes."""

from typing import Literal
from datetime import datetime, timezone

from fastapi import APIRouter, BackgroundTasks, HTTPException, Query
from pydantic import BaseModel, Field

from app.db import get_conn
from app.interests import (
    build_interest_filters,
    matches_interests,
    read_interests,
    source_text,
    subcategory_tags,
)
from app.scheduler import run_requested_summaries
from app.summary_progress import get_article_progress
from app.ranking import rank_articles


router = APIRouter(prefix="/api", tags=["articles"])


class ArticleTag(BaseModel):
    kind: Literal['topic', 'team']
    label: str
    parent: str | None = None


class ArticleListItem(BaseModel):
    id: int
    title: str
    source: str
    category: str
    published_at: str | None
    url: str
    summary_status: Literal["unrequested", "pending", "done", "failed"]
    read_at: str | None
    original_opened_at: str | None
    subcategory_tags: list[ArticleTag] = Field(default_factory=list)


class ReadStatus(BaseModel):
    read_at: str


class OriginalOpenStatus(BaseModel):
    original_opened_at: str


class ArticleProgressResponse(BaseModel):
    stage: Literal['unrequested', 'queued', 'extracting', 'summarizing', 'retrying', 'saving', 'done', 'failed', 'interrupted']
    percentage: int
    elapsed_seconds: int
    estimated: bool


@router.get('/articles/{article_id}/progress', response_model=ArticleProgressResponse)
def article_progress(article_id: int) -> dict[str, object]:
    """Expose metadata without article text or partial model output."""
    with get_conn() as conn:
        row = conn.execute('SELECT summary_status FROM articles WHERE id = ?', (article_id,)).fetchone()
    if row is None:
        raise HTTPException(status_code=404, detail='Article not found')
    return get_article_progress(article_id, row['summary_status'])


class SummaryRequest(BaseModel):
    summary_status: Literal["pending", "done"]


class ArticleDetail(BaseModel):
    id: int
    title: str
    source: str
    category: str
    published_at: str | None
    url: str
    summary_facts: str
    summary_impact: str
    read_at: str | None
    original_opened_at: str | None
    summary_version_id: str | None
    subcategory_tags: list[ArticleTag] = Field(default_factory=list)


@router.get("/articles", response_model=list[ArticleListItem])
def list_articles(
    category: str | None = None,
    limit: int = Query(default=50, ge=1),
    q: str | None = Query(default=None, max_length=200),
    sort: Literal['legacy', 'recent', 'briefing'] = 'legacy',
) -> list[dict[str, object]]:
    """Return headlines and their summary state, optionally filtered."""
    categories = list(
        dict.fromkeys(part.strip() for part in (category or "").split(",") if part.strip())
    )
    where = ["summary_status IN ('unrequested', 'pending', 'done', 'failed')"]
    parameters: list[object] = []
    if categories:
        placeholders = ", ".join("?" for _ in categories)
        where.append(f"(category IN ({placeholders}) OR EXISTS (SELECT 1 FROM article_discoveries d WHERE d.article_id = articles.id AND d.category IN ({placeholders})))")
        parameters.extend(categories)
        parameters.extend(categories)
    search = (q or "").strip()
    if search:
        # Treat wildcard characters as literal user input on both databases.
        pattern = "%" + search.replace("!", "!!").replace("%", "!%").replace("_", "!_") + "%"
        fields = ("title", "source", "category", "raw_excerpt", "summary_facts", "summary_impact")
        where.append("(" + " OR ".join(
            f"LOWER(COALESCE({field}, '')) LIKE LOWER(?) ESCAPE '!'" for field in fields
        ) + ")")
        parameters.extend([pattern] * len(fields))
    order = "published_at DESC NULLS LAST, id DESC"
    if sort == 'legacy':
        order = "CASE WHEN summary_status = 'done' THEN 0 ELSE 1 END, " + order

    with get_conn() as conn:
        preferences = conn.execute("SELECT focused_interests FROM preferences WHERE id = 1").fetchone()
        filters = build_interest_filters(preferences["focused_interests"]) if preferences else {}
        interests = read_interests(preferences["focused_interests"]) if preferences else {}
        # Both strict matching and briefing ranking must precede the public limit.
        limit_in_sql = not filters and sort != 'briefing'
        if limit_in_sql:
            parameters.append(limit)
        rows = conn.execute(
            f"""
            SELECT id, title, source, category, published_at, url, summary_status, read_at, original_opened_at,
                   raw_excerpt, COALESCE((SELECT publisher_key FROM feeds WHERE feeds.id = articles.feed_id), source) AS publisher_key
            FROM articles
            WHERE {' AND '.join(where)}
            ORDER BY {order}
            {'LIMIT ?' if limit_in_sql else ''}
            """,
            parameters,
        ).fetchall()

        membership = {}
        for discovery in conn.execute('SELECT DISTINCT article_id, category FROM article_discoveries').fetchall():
            membership.setdefault(discovery['article_id'], set()).add(discovery['category'])
        result = []
        for row in rows:
            article = dict(row)
            member_categories = membership.get(article['id'], set()) | {article['category']}
            eligible_categories = member_categories & set(categories) if categories else member_categories
            text = source_text(article)
            matching_categories = {category for category in eligible_categories
                                   if matches_interests({'category': category}, filters, text=text)}
            if not matching_categories:
                continue
            article['categories'] = matching_categories
            article['subcategory_tags'] = subcategory_tags(article, interests, text=text)
            result.append(article)
            if sort != 'briefing' and len(result) == limit:
                break
        if sort == 'briefing':
            result = rank_articles(result, interests, limit)
    # Internal ranking and matching inputs must never escape public responses.
    fields = ArticleListItem.model_fields
    return [{key: row[key] for key in fields} for row in result]


@router.post("/articles/{article_id}/read", response_model=ReadStatus)
def mark_article_read(article_id: int) -> dict[str, str]:
    """Persist the first summary open without changing the summary state."""
    with get_conn() as conn:
        row = conn.execute(
            """
            UPDATE articles SET read_at = COALESCE(read_at, ?)
            WHERE id = ? RETURNING read_at
            """,
            (datetime.now(timezone.utc).isoformat(), article_id),
        ).fetchone()
    if row is None:
        raise HTTPException(status_code=404, detail="Article not found")
    return dict(row)


@router.post("/articles/{article_id}/original-opened", response_model=OriginalOpenStatus)
def mark_original_opened(article_id: int) -> dict[str, str]:
    """Record a source-link open independently of summary reading or generation."""
    with get_conn() as conn:
        row = conn.execute(
            """
            UPDATE articles SET original_opened_at = COALESCE(original_opened_at, ?)
            WHERE id = ? RETURNING original_opened_at
            """,
            (datetime.now(timezone.utc).isoformat(), article_id),
        ).fetchone()
    if row is None:
        raise HTTPException(status_code=404, detail="Article not found")
    return dict(row)


@router.post("/articles/{article_id}/summarize", response_model=SummaryRequest)
def request_summary(article_id: int, background_tasks: BackgroundTasks, regenerate: bool = False) -> dict[str, str]:
    """Queue once. Regeneration is an operator-only CLI action."""
    if regenerate:
        raise HTTPException(status_code=403, detail="Regeneration is restricted to the operator command")
    eligible = ['unrequested', 'failed']
    placeholders = ', '.join('?' for _ in eligible)
    with get_conn() as conn:
        queued = conn.execute(
            f"""
            UPDATE articles SET summary_status = 'pending'
            WHERE id = ? AND summary_status IN ({placeholders})
            RETURNING id
            """,
            (article_id, *eligible),
        ).fetchone()
        row = conn.execute(
            "SELECT summary_status FROM articles WHERE id = ?", (article_id,)
        ).fetchone()
    if row is None:
        raise HTTPException(status_code=404, detail="Article not found")
    if queued is not None:
        background_tasks.add_task(run_requested_summaries)
    return {"summary_status": row["summary_status"]}


@router.get("/articles/{article_id}", response_model=ArticleDetail)
def get_article(article_id: int) -> dict[str, object]:
    """Return one completed article summary without pipeline-only full text."""
    with get_conn() as conn:
        row = conn.execute(
            """
            SELECT id, title, source, category, published_at, url,
                   summary_facts, summary_impact, read_at, original_opened_at, summary_version_id, raw_excerpt
            FROM articles
            WHERE id = ? AND summary_status = 'done'
            """,
            (article_id,),
        ).fetchone()
        preferences = conn.execute("SELECT focused_interests FROM preferences WHERE id = 1").fetchone()

    if row is None:
        raise HTTPException(status_code=404, detail="Article not found")
    article = dict(row)
    interests = read_interests(preferences["focused_interests"]) if preferences else {}
    article["subcategory_tags"] = subcategory_tags(row, interests)
    del article["raw_excerpt"]
    return article


@router.get("/categories", response_model=list[str])
def list_categories() -> list[str]:
    """Return the distinct seeded feed categories in stable display order."""
    with get_conn() as conn:
        rows = conn.execute(
            "SELECT DISTINCT category FROM feeds ORDER BY category"
        ).fetchall()
    return [row["category"] for row in rows]
