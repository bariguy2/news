"""Article and category API routes."""

from itertools import batched
from typing import Literal
from datetime import date, datetime, timedelta, timezone
import json
from uuid import uuid4

from fastapi import APIRouter, BackgroundTasks, Depends, HTTPException, Query, Request
from pydantic import BaseModel, Field

from app.db import get_conn, PostgresConnection
from app.config import ARCHIVE_DAYS, RECENCY_WINDOW_HOURS
from app.feed_query import matching_categories, refresh_features, select_articles, select_publishers
from app.ingest.schedule import parse_categories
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
from app.feed_cache import cached_candidates, invalidate_feed
from app.telemetry import event
from app.accounts import AccountDependency, article_state, article_states, preference_row, require_account
from app.summarize.style import SummaryStyle


router = APIRouter(prefix="/api", tags=["articles"], dependencies=[Depends(require_account)])


class ArticleTag(BaseModel):
    kind: Literal['topic', 'team', 'country']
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
    if row["summary_status"] in ("done", "failed"):
        # Progress may observe a result published by another backend process.
        invalidate_feed()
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


def article_memberships(conn, ids=None):
    membership = {}
    # A 50-card page should not load a month of unrelated discoveries.
    batches = (None,) if ids is None else batched(ids, 400)
    for batch in batches:
        query = 'SELECT DISTINCT article_id, category FROM article_discoveries'
        if batch:
            query += ' WHERE article_id IN (' + ', '.join('?' for _ in batch) + ')'
        for discovery in conn.execute(query, batch or ()).fetchall():
            membership.setdefault(discovery['article_id'], set()).add(discovery['category'])
    return membership


def matching_article_categories(article, membership, categories, filters, text):
    eligible = membership.get(article['id'], set()) | {article['category']}
    if categories:
        eligible &= categories
    return {category for category in eligible if matches_interests({'category': category}, filters, text=text)}


def opened_condition(account):
    if account is None:
        return "(read_at IS NOT NULL OR original_opened_at IS NOT NULL)", []
    return """EXISTS (SELECT 1 FROM account_article_state r
        WHERE r.account_id = ? AND r.article_url = articles.url
        AND (r.read_at IS NOT NULL OR r.original_opened_at IS NOT NULL))""", [account.id]


def article_conditions(categories, q, publisher, published_on, published_from, published_to):
    where = ["summary_status IN ('unrequested', 'pending', 'done', 'failed')"]
    parameters: list[object] = []
    if categories:
        placeholders = ", ".join("?" for _ in categories)
        where.append(f"(category IN ({placeholders}) OR EXISTS (SELECT 1 FROM article_discoveries d WHERE d.article_id = articles.id AND d.category IN ({placeholders})))")
        parameters.extend(categories)
        parameters.extend(categories)
    search = (q or "").strip()
    publisher_name = (publisher or "").strip()
    if publisher_name:
        where.append("LOWER(source) = LOWER(?)")
        parameters.append(publisher_name)
    if published_from and published_to and published_from > published_to:
        raise HTTPException(status_code=422, detail="Start date must be on or before end date")
    if published_on is None and published_from is None and published_to is None:
        # Quantize the cutoff to retain shared page-cache hits between polls.
        cutoff = datetime.now(timezone.utc).replace(second=0, microsecond=0) - timedelta(hours=RECENCY_WINDOW_HOURS)
        where.append("(archived_day IS NULL OR published_at >= ?)")
        parameters.append(cutoff.isoformat())
    for day, operator in ((published_on, "="), (published_from, ">="), (published_to, "<=")):
        if day is not None:
            where.append(f"SUBSTR(published_at, 1, 10) {operator} ?")
            parameters.append(day.isoformat())
    if search:
        # Treat wildcard characters as literal user input on both databases.
        pattern = "%" + search.replace("!", "!!").replace("%", "!%").replace("_", "!_") + "%"
        fields = ("title", "source", "category", "raw_excerpt", "summary_facts", "summary_impact")
        where.append("(" + " OR ".join(
            f"LOWER(COALESCE({field}, '')) LIKE LOWER(?) ESCAPE '!'" for field in fields
        ) + ")")
        parameters.extend([pattern] * len(fields))
    return where, parameters


class DayProgress(BaseModel):
    total: int
    read: int


@router.get('/calendar', response_model=dict[str, DayProgress])
def calendar_progress(
    q: str | None = Query(default=None, max_length=200),
    publisher: str | None = Query(default=None, max_length=200),
    account: AccountDependency = None,
):
    """One bounded window of stored matches, independent of the card page and read filter."""
    today = datetime.now(timezone.utc).date()
    with get_conn() as conn:
        prefs = preference_row(conn, account)
        categories = sorted(parse_categories(prefs['selected_categories'])) if prefs else []
        if not categories:
            return {}
        filters = build_interest_filters(prefs['focused_interests'])
        where, params = article_conditions(categories, q, publisher, None, today - timedelta(days=ARCHIVE_DAYS), today)
        opened, values = opened_condition(account)
        predicate = ' AND '.join(where)
        if isinstance(conn, PostgresConnection):
            if filters:
                refresh_features(conn, where, params)
            membership, binds = matching_categories(categories, filters)
            rows = conn.execute(f"""
                SELECT SUBSTR(a.published_at, 1, 10) AS day, COUNT(*) AS total,
                       SUM(CASE WHEN a.opened THEN 1 ELSE 0 END) AS seen
                FROM (SELECT id, category, published_at, feed_match_text, {opened} AS opened
                      FROM articles WHERE {predicate}) a {membership}
                GROUP BY SUBSTR(a.published_at, 1, 10)
            """, (*values, *params, *binds))
            return {row['day']: DayProgress(total=row['total'], read=row['seen']) for row in rows}

        if not filters:
            rows = conn.execute(f"""
                SELECT SUBSTR(published_at, 1, 10) AS day, COUNT(*) AS total,
                       SUM(CASE WHEN {opened} THEN 1 ELSE 0 END) AS seen
                FROM articles WHERE {predicate} GROUP BY SUBSTR(published_at, 1, 10)
            """, (*values, *params))
            return {row['day']: DayProgress(total=row['total'], read=row['seen']) for row in rows}

        membership = article_memberships(conn)
        selected = set(categories)
        days = {}
        rows = conn.execute(f"""SELECT id, title, category, raw_excerpt,
            SUBSTR(published_at, 1, 10) AS day, {opened} AS opened
            FROM articles WHERE {predicate}""", (*values, *params))
        for row in rows:
            if not matching_article_categories(row, membership, selected, filters, source_text(row)):
                continue
            if row['day'] not in days:
                days[row['day']] = DayProgress(total=0, read=0)
            day = days[row['day']]
            day.total += 1
            day.read += int(row['opened'])
        return days


@router.get("/articles", response_model=list[ArticleListItem])
def list_articles(
    category: str | None = None,
    limit: int = Query(default=50, ge=1),
    q: str | None = Query(default=None, max_length=200),
    sort: Literal['legacy', 'recent', 'oldest', 'briefing'] = 'legacy',
    publisher: str | None = Query(default=None, max_length=200),
    published_on: date | None = None,
    published_from: date | None = None,
    published_to: date | None = None,
    reading: Literal['all', 'read', 'unread'] = 'all',
    account: AccountDependency = None,
) -> list[dict[str, object]]:
    """Return headlines and their summary state, optionally filtered."""
    categories = list(
        dict.fromkeys(part.strip() for part in (category or "").split(",") if part.strip())
    )
    where, parameters = article_conditions(categories, q, publisher, published_on, published_from, published_to)
    if reading != 'all':
        predicate, values = opened_condition(account)
        where.append(predicate if reading == 'read' else 'NOT ' + predicate)
        parameters.extend(values)
    order = "published_at DESC NULLS LAST, id DESC"
    if sort == 'legacy':
        order = "CASE WHEN summary_status = 'done' THEN 0 ELSE 1 END, " + order
    elif sort == 'oldest':
        order = "published_at ASC NULLS LAST, id ASC"

    with get_conn() as conn:
        preferences = preference_row(conn, account)
        filters = build_interest_filters(preferences["focused_interests"]) if preferences else {}
        interests = read_interests(preferences["focused_interests"]) if preferences else {}
        if isinstance(conn, PostgresConnection):
            cache_key = ('postgres-page-v1', tuple(where), tuple(parameters), sort, order,
                         limit, tuple(categories), json.dumps(interests, sort_keys=True))

            def load_page():
                return select_articles(conn, where, parameters, categories, filters, interests, sort, order, limit)

            rows = cached_candidates(cache_key, load_page) if reading == 'all' else load_page()
            result = [dict(row) for row in rows]
        else:
            # Both strict matching and briefing ranking must precede the public limit.
            limit_in_sql = not filters and sort != 'briefing'
            if limit_in_sql:
                parameters.append(limit)

            def load_candidates():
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
                return [dict(row) for row in rows], article_memberships(conn, (row['id'] for row in rows))

            cache_key = (tuple(where), tuple(parameters), order, limit_in_sql)
            rows, membership = cached_candidates(cache_key, load_candidates) if reading == 'all' else load_candidates()
            requested_categories = set(categories)
            result = []
            for row in rows:
                article = dict(row)
                text = source_text(article)
                matching_categories = matching_article_categories(article, membership, requested_categories, filters, text)
                if not matching_categories:
                    continue
                article['categories'] = matching_categories
                result.append(article)
                if sort != 'briefing' and len(result) == limit:
                    break
            if sort == 'briefing':
                result = rank_articles(result, interests, limit)

        if account is not None:
            # Personal state is fetched for this page and never stored in the shared cache.
            states = article_states(conn, account, (article['url'] for article in result))
            for article in result:
                state = states.get(article['url'], {})
                article.update(read_at=state.get("read_at"), original_opened_at=state.get("original_opened_at"))
    for article in result:
        article["subcategory_tags"] = subcategory_tags(article, interests)
    # Internal ranking and matching inputs must never escape public responses.
    fields = ArticleListItem.model_fields
    return [{key: row[key] for key in fields} for row in result]


@router.post("/articles/{article_id}/read", response_model=ReadStatus)
def mark_article_read(article_id: int, account: AccountDependency = None) -> dict[str, str]:
    """Persist the first summary open without changing the summary state."""
    with get_conn() as conn:
        if account:
            return record_account_open(conn, account, article_id, "read_at")
        row = conn.execute(
            """
            UPDATE articles SET read_at = COALESCE(read_at, ?)
            WHERE id = ? RETURNING url, read_at
            """,
            (datetime.now(timezone.utc).isoformat(), article_id),
        ).fetchone()
        if row is None:
            raise HTTPException(status_code=404, detail="Article not found")
        conn.execute("""INSERT INTO local_article_state(article_url, read_at) VALUES (?, ?)
            ON CONFLICT(article_url) DO UPDATE SET read_at = COALESCE(local_article_state.read_at, excluded.read_at)""",
            (row["url"], row["read_at"]))
    invalidate_feed()
    return {"read_at": row["read_at"]}


@router.post("/articles/{article_id}/original-opened", response_model=OriginalOpenStatus)
def mark_original_opened(article_id: int, account: AccountDependency = None) -> dict[str, str]:
    """Record a source-link open independently of summary reading or generation."""
    with get_conn() as conn:
        if account:
            return record_account_open(conn, account, article_id, "original_opened_at")
        row = conn.execute(
            """
            UPDATE articles SET original_opened_at = COALESCE(original_opened_at, ?)
            WHERE id = ? RETURNING url, original_opened_at
            """,
            (datetime.now(timezone.utc).isoformat(), article_id),
        ).fetchone()
        if row is None:
            raise HTTPException(status_code=404, detail="Article not found")
        conn.execute("""INSERT INTO local_article_state(article_url, original_opened_at) VALUES (?, ?)
            ON CONFLICT(article_url) DO UPDATE SET original_opened_at = COALESCE(local_article_state.original_opened_at, excluded.original_opened_at)""",
            (row["url"], row["original_opened_at"]))
    invalidate_feed()
    return {"original_opened_at": row["original_opened_at"]}


def record_account_open(conn, account, article_id, field):
    # Field is chosen only by the two handlers above.
    article = conn.execute("SELECT url FROM articles WHERE id = ?", (article_id,)).fetchone()
    if article is None:
        raise HTTPException(404, "Article not found")
    row = conn.execute(f"""
        INSERT INTO account_article_state(account_id, article_url, {field}) VALUES (?, ?, ?)
        ON CONFLICT(account_id, article_url) DO UPDATE
        SET {field} = COALESCE(account_article_state.{field}, excluded.{field})
        RETURNING {field}
    """, (account.id, article["url"], datetime.now(timezone.utc).isoformat())).fetchone()
    return dict(row)


@router.post("/articles/{article_id}/summarize", response_model=SummaryRequest)
def request_summary(
    article_id: int,
    background_tasks: BackgroundTasks,
    regenerate: bool = False,
    request: Request = None,
    account: AccountDependency = None,
) -> dict[str, str]:
    """Queue once. Regeneration is an operator-only CLI action."""
    if regenerate:
        raise HTTPException(status_code=403, detail="Regeneration is restricted to the operator command")
    eligible = ['unrequested', 'failed']
    placeholders = ', '.join('?' for _ in eligible)
    with get_conn() as conn:
        preferences = preference_row(conn, account)
        style = preferences["summary_style"] if preferences else SummaryStyle().model_dump_json()
        queued = conn.execute(
            f"""
            UPDATE articles SET summary_status = 'pending', summary_requested_at = ?, summary_request_id = ?,
                requested_summary_style = ?
            WHERE id = ? AND summary_status IN ({placeholders})
            RETURNING id
            """,
            (datetime.now(timezone.utc).isoformat(), uuid4().hex, style, article_id, *eligible),
        ).fetchone()
        row = conn.execute(
            "SELECT summary_status FROM articles WHERE id = ?", (article_id,)
        ).fetchone()
    if row is None:
        raise HTTPException(status_code=404, detail="Article not found")
    if queued is not None:
        from app.dashboard_store import requested
        requested(article_id)
        invalidate_feed()
        background_tasks.add_task(run_requested_summaries)
    event('summary_requested', article_id=article_id,
          outcome='queued' if queued is not None else row['summary_status'])
    from app.activity import record_request
    record_request(request, article_id, 'queued' if queued is not None else row['summary_status'])
    return {"summary_status": row["summary_status"]}


@router.get("/articles/{article_id}", response_model=ArticleDetail)
def get_article(article_id: int, account: AccountDependency = None) -> dict[str, object]:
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
        preferences = preference_row(conn, account)
        state = article_state(conn, account, row["url"]) if row else {}

    if row is None:
        raise HTTPException(status_code=404, detail="Article not found")
    article = dict(row)
    article.update(state)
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


@router.get('/publishers', response_model=list[str])
def list_publishers(account: AccountDependency = None) -> list[str]:
    """Return enabled sources with articles eligible for the saved briefing."""
    with get_conn() as conn:
        preferences = preference_row(conn, account)
        categories = set(parse_categories(preferences['selected_categories'])) if preferences else set()
        if not categories:
            return []
        filters = build_interest_filters(preferences['focused_interests']) if preferences else {}
        if isinstance(conn, PostgresConnection):
            names = select_publishers(conn, sorted(categories), filters)
            return sorted(names, key=lambda name: (name.casefold(), name))
        membership = article_memberships(conn)
        rows = conn.execute('''
            SELECT id, title, source, category, raw_excerpt FROM articles
            WHERE summary_status IN ('unrequested', 'pending', 'done', 'failed')
              AND EXISTS (SELECT 1 FROM feeds WHERE feeds.name = articles.source AND enabled = 1)
        ''').fetchall()
    names = set()
    for row in rows:
        if row['source'] in names:
            continue
        if matching_article_categories(row, membership, categories, filters, source_text(row)):
            names.add(row['source'])
    return sorted(names, key=lambda name: (name.casefold(), name))
