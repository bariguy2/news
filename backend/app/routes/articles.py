"""Article and category API routes."""

from typing import Literal
import json
from datetime import datetime, timezone

from fastapi import APIRouter, BackgroundTasks, HTTPException, Query
from pydantic import BaseModel

from app.db import get_conn
from app.scheduler import run_requested_summaries
from app.summary_progress import get_article_progress
from app.ranking import rank_articles


router = APIRouter(prefix="/api", tags=["articles"])


class ArticleListItem(BaseModel):
    id: int
    title: str
    source: str
    category: str
    published_at: str | None
    url: str
    summary_status: Literal["unrequested", "pending", "done", "failed"]
    read_at: str | None


class ReadStatus(BaseModel):
    read_at: str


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
    summary_version_id: str | None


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
    if sort != 'briefing':
        parameters.append(limit)

    with get_conn() as conn:
        rows = conn.execute(
            f"""
            SELECT id, title, source, category, published_at, url, summary_status, read_at,
                   raw_excerpt, COALESCE((SELECT publisher_key FROM feeds WHERE feeds.id = articles.feed_id), source) AS publisher_key
            FROM articles
            WHERE {' AND '.join(where)}
            ORDER BY {order}
            {'LIMIT ?' if sort != 'briefing' else ''}
            """,
            parameters,
        ).fetchall()

        result = [dict(row) for row in rows]
        if sort == 'briefing':
            preference = conn.execute('SELECT focused_interests FROM preferences WHERE id = 1').fetchone()
            try:
                interests = json.loads(preference['focused_interests']) if preference else {}
                if not isinstance(interests, dict):
                    interests = {}
            except (ValueError, TypeError):
                interests = {}
            membership = {}
            for discovery in conn.execute('SELECT DISTINCT article_id, category FROM article_discoveries').fetchall():
                membership.setdefault(discovery['article_id'], set()).add(discovery['category'])
            for article in result:
                member_categories = membership.get(article['id'], set()) | {article['category']}
                article['categories'] = member_categories & set(categories) if categories else member_categories
            result = rank_articles(result, interests, limit)
    # Internal ranking inputs must never escape even when this function is reused.
    fields = ArticleListItem.model_fields
    return [{key: row[key] for key in fields} for row in result]


@router.post("/articles/{article_id}/read", response_model=ReadStatus)
def mark_article_read(article_id: int) -> dict[str, str]:
    """Persist the first open time without changing the summary state."""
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
                   summary_facts, summary_impact, read_at, summary_version_id
            FROM articles
            WHERE id = ? AND summary_status = 'done'
            """,
            (article_id,),
        ).fetchone()

    if row is None:
        raise HTTPException(status_code=404, detail="Article not found")
    return dict(row)


@router.get("/categories", response_model=list[str])
def list_categories() -> list[str]:
    """Return the distinct seeded feed categories in stable display order."""
    with get_conn() as conn:
        rows = conn.execute(
            "SELECT DISTINCT category FROM feeds ORDER BY category"
        ).fetchall()
    return [row["category"] for row in rows]
