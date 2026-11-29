"""Restart-safe pipeline orchestration and APScheduler configuration."""

from concurrent.futures import Future, ThreadPoolExecutor, as_completed
from contextvars import copy_context
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
import json
import logging
import sqlite3
from threading import Event, Lock
from uuid import uuid4

from apscheduler.schedulers.background import BackgroundScheduler

from app import config
from app.config import (
    AUTO_SUMMARY_LIMIT,
    COLLECTION_MODE,
    PIPELINE_CONCURRENCY,
    RECENCY_WINDOW_HOURS,
    REFRESH_INTERVAL_MINUTES,
)
from app.db import DatabaseConnection, get_conn, write_transaction
from app.ingest.extract import extract_full_text
from app.ingest.rss import fetch_all_feeds
from app.summarize.service import Generation, summarize_text
from app.summarize.versions import save_version
from app.summarize.style import SummaryStyle
from app.summary_progress import start_batch, update_article, finish_article, interrupt_batch
from app.feed_cache import invalidate_feed
from app.telemetry import event, log_context, timed
from app.telemetry import operation_id
from app import dashboard_store as dashboard


logger = logging.getLogger(__name__)

PIPELINE_JOB_ID = "news-refresh"
_pipeline_lock = Lock()
_summary_shutdown = Event()
_pipeline_running = False
_pipeline_rerun_requested = False
_pipeline_rerun_fetch_requested = False


@dataclass(frozen=True)
class ArticleResult:
    """Worker output; the coordinator alone publishes article/version changes."""

    article_id: int
    extracted_text: str | None
    extraction_ok: bool
    summary: Generation | None


def _utc_now() -> datetime:
    return datetime.now(UTC)


def _selected_categories(conn: DatabaseConnection) -> list[str]:
    if config.AUTH_MODE == "supabase":
        from app.ingest.storage import selected_categories
        return selected_categories(conn)
    row = conn.execute(
        "SELECT selected_categories FROM preferences WHERE id = 1"
    ).fetchone()
    if row is None:
        return []

    try:
        decoded = json.loads(row["selected_categories"])
    except (TypeError, json.JSONDecodeError):
        logger.error("Stored category preferences are not valid JSON")
        return []

    if not isinstance(decoded, list):
        logger.error("Stored category preferences are not a list")
        return []

    return list(
        dict.fromkeys(
            category.strip()
            for category in decoded
            if isinstance(category, str) and category.strip()
        )
    )


def _summary_style(conn: DatabaseConnection) -> SummaryStyle:
    if config.AUTH_MODE == "supabase":
        return SummaryStyle()
    row = conn.execute('SELECT summary_style FROM preferences WHERE id = 1').fetchone()
    return _parse_summary_style(row['summary_style'] if row else None)


def _parse_summary_style(raw) -> SummaryStyle:
    if raw is None:
        return SummaryStyle()
    try:
        return SummaryStyle.model_validate(json.loads(raw))
    except (ValueError, TypeError):
        logger.warning('Invalid stored summary style; using defaults')
        return SummaryStyle()


def _process_article(article: dict[str, object], style: SummaryStyle) -> ArticleResult:
    article_id = int(article["id"])
    extracted_text = None
    extraction_ok = False
    summary = None

    try:
        event('summary_started')
        dashboard.stage(article_id, operation_id(), 'extracting')
        update_article(article_id, 'extracting', 2)
        with timed('extraction'):
            extracted_text, extraction_ok = extract_full_text(str(article["url"]))
        event('extraction_result', outcome='full_text' if extraction_ok else 'rss_fallback')
        summary_input = (
            extracted_text
            if extraction_ok and extracted_text
            else str(article["raw_excerpt"] or "")
        )
        dashboard.stage(article_id, operation_id(), 'summarizing')
        with timed('generation'):
            summary = summarize_text(summary_input, style=style, on_progress=lambda stage, percent:
                                     update_article(article_id, stage, percent))
        event('summary_generated', outcome='validated' if summary else 'failed')
    except Exception:
        logger.exception("Unexpected pipeline failure for article %s", article_id)

    return ArticleResult(
        article_id=article_id,
        extracted_text=extracted_text,
        extraction_ok=extraction_ok,
        summary=summary,
    )


def _save_article_result(conn: DatabaseConnection, result: ArticleResult) -> bool:
    if result.summary is None:
        conn.execute(
            """
            UPDATE articles
            SET extracted_text = ?,
                extraction_ok = ?,
                summary_status = 'failed'
            WHERE id = ?
            """,
            (result.extracted_text, int(result.extraction_ok), result.article_id),
        )
        return False

    summary = result.summary
    article = conn.execute('SELECT url FROM articles WHERE id = ?', (result.article_id,)).fetchone()
    if article is None:
        return False
    save_version(conn, result.article_id, article['url'], summary.facts, summary.impact,
                 provider=summary.provider, model=summary.model, prompt_version=summary.prompt_version,
                 input_hash=summary.input_hash)
    conn.execute(
        """
        UPDATE articles
        SET extracted_text = ?,
            extraction_ok = ?,
            summary_facts = ?,
            summary_impact = ?,
            summary_status = 'done'
        WHERE id = ?
        """,
        (
            result.extracted_text,
            int(result.extraction_ok),
            summary.facts,
            summary.impact,
            result.article_id,
        ),
    )
    return True


def _submit_article(
    executor: ThreadPoolExecutor,
    article: dict[str, object] | sqlite3.Row,
    style: SummaryStyle,
) -> Future[ArticleResult]:
    article = dict(article)
    if article.get("requested_summary_style"):
        style = _parse_summary_style(article["requested_summary_style"])
    operation_id = uuid4().hex
    # Explicitly copy into the executor; ContextVars alone do not cross threads.
    # Article identity connects separate requests and restart attempts; operation
    # identity is new for each processing attempt.
    with log_context(article_id=article['id'], operation_id=operation_id, request_id=None):
        context = copy_context()
    future = executor.submit(context.run, _process_article, article, style)
    future.news_operation_id = operation_id
    return future


def _run_pipeline_cycle(*, fetch_feeds: bool = True) -> None:
    if _summary_shutdown.is_set():
        return
    fetched_count = 0
    summarized_count = 0
    failed_count = 0
    purged_count = 0

    with get_conn() as conn:
        categories = _selected_categories(conn) if fetch_feeds else []
        if not categories and fetch_feeds:
            logger.info("Pipeline skipped because no categories are selected")
            return

        style = _summary_style(conn) if fetch_feeds else None

        now = _utc_now()
        cutoff = (now - timedelta(hours=RECENCY_WINDOW_HOURS)).isoformat()
        purged_count = conn.execute(
            """
            DELETE FROM articles
            WHERE COALESCE(published_at, fetched_at) < ?
            """,
            (cutoff,),
        ).rowcount if fetch_feeds else 0
        if fetch_feeds:
            conn.commit()

        new_article_ids = fetch_all_feeds(conn, categories, now=now) if fetch_feeds else []
        fetched_count = len(new_article_ids)
        if new_article_ids:
            # Only this fetch's newest headlines get automatic summaries. Never
            # promote the untouched backlog on later refreshes or restarts.
            placeholders = ', '.join('?' for _ in new_article_ids)
            auto_articles = conn.execute(
                f"""
                SELECT id FROM articles
                WHERE id IN ({placeholders}) AND summary_status = 'unrequested'
                ORDER BY COALESCE(published_at, fetched_at) DESC, id DESC
                LIMIT ?
                """,
                [*new_article_ids, AUTO_SUMMARY_LIMIT],
            ).fetchall()
            for article in auto_articles:
                conn.execute(
                    "UPDATE articles SET summary_status = 'pending', summary_requested_at=?, summary_request_id=? WHERE id = ?",
                    (now.isoformat(), uuid4().hex, article['id']),
                )
        if fetch_feeds:
            conn.commit()
        if new_article_ids or purged_count:
            invalidate_feed()

        placeholders = ", ".join("?" for _ in categories)
        category_filter = f"AND category IN ({placeholders})" if fetch_feeds else ""
        pending_articles = conn.execute(
            f"""
            SELECT a.id, a.url, a.raw_excerpt, a.requested_summary_style, p.summary_style
            FROM articles a LEFT JOIN preferences p ON p.id = 1
            WHERE a.summary_status = 'pending'
              {category_filter}
            ORDER BY COALESCE(a.published_at, a.fetched_at) DESC, a.id DESC
            """,
            categories if fetch_feeds else [],
        ).fetchall()

        if not pending_articles and not fetch_feeds:
            return
        if not fetch_feeds:
            style = _parse_summary_style(pending_articles[0]['summary_style']) if config.AUTH_MODE == 'local' else SummaryStyle()

        conn.commit()

    start_batch([article['id'] for article in pending_articles])
    if pending_articles:
        event('pending_work_dispatched', pending=len(pending_articles))
    article_iterator = iter(pending_articles)
    with ThreadPoolExecutor(max_workers=PIPELINE_CONCURRENCY) as executor:
        futures: dict[Future[ArticleResult], int] = {}
        for article in article_iterator:
            future = _submit_article(executor, article, style)
            futures[future] = article["id"]
            if len(futures) == PIPELINE_CONCURRENCY:
                break

        while futures:
            future = next(as_completed(tuple(futures)))
            article_id = futures.pop(future)
            try:
                result = future.result()
            except Exception:
                logger.exception(
                    "Unexpected worker failure for article %s", article_id
                )
                result = ArticleResult(article_id, None, False, None)

            with log_context(article_id=article_id, operation_id=future.news_operation_id, request_id=None):
                dashboard.stage(article_id, future.news_operation_id, 'saving')
                with timed('summary_commit'):
                    success = write_transaction(lambda writer: _save_article_result(writer, result))
                event('summary_finished', outcome='saved' if success else 'failed')
                dashboard.finished(article_id, future.news_operation_id, success)
                dashboard.pulse('summaries', 'running')
            invalidate_feed()
            if success:
                summarized_count += 1
            else:
                failed_count += 1
            finish_article(article_id, success)

            next_article = None if _summary_shutdown.is_set() else next(article_iterator, None)
            if next_article is not None:
                next_future = _submit_article(executor, next_article, style)
                futures[next_future] = next_article["id"]

    logger.info(
        "Pipeline complete: fetched=%d summarized=%d failed=%d purged=%d",
        fetched_count,
        summarized_count,
        failed_count,
        purged_count,
    )


def _run_legacy_pipeline(*, fetch_feeds: bool = True) -> None:
    """Run one pipeline cycle and honor refreshes queued while it is active."""
    global _pipeline_running, _pipeline_rerun_requested, _pipeline_rerun_fetch_requested

    with _pipeline_lock:
        if _pipeline_running:
            _pipeline_rerun_requested = True
            _pipeline_rerun_fetch_requested |= fetch_feeds
            logger.info("Pipeline rerun queued because another run is active")
            return
        _pipeline_running = True

    try:
        while True:
            try:
                _run_pipeline_cycle(fetch_feeds=fetch_feeds)
            except Exception:
                interrupt_batch()
                logger.exception("Pipeline run failed")

            with _pipeline_lock:
                if _pipeline_rerun_requested:
                    _pipeline_rerun_requested = False
                    fetch_feeds = _pipeline_rerun_fetch_requested
                    _pipeline_rerun_fetch_requested = False
                    should_rerun = True
                else:
                    _pipeline_running = False
                    should_rerun = False

            if not should_rerun:
                return
            logger.info("Starting queued pipeline rerun")
    except BaseException:
        interrupt_batch()
        with _pipeline_lock:
            _pipeline_running = False
        raise


def run_requested_summaries() -> None:
    """Drain persisted summary requests without fetching RSS again."""
    if not _summary_shutdown.is_set():
        dashboard.pulse('summaries', 'running')
        try:
            _run_legacy_pipeline(fetch_feeds=False)
        finally:
            dashboard.pulse('summaries', 'running' if _pipeline_running else 'idle')


def run_pipeline(*, fetch_feeds: bool = True) -> None:
    if COLLECTION_MODE == 'legacy':
        _run_legacy_pipeline(fetch_feeds=fetch_feeds)
    elif fetch_feeds:
        from app.ingest.storage import request_refresh
        request_refresh()
    else:
        run_requested_summaries()


def stop_summary_dispatch() -> None:
    """Finish in-flight work, leaving undispatched requests durable for restart."""
    _summary_shutdown.set()
    event('summary_dispatch_stopped')


def create_scheduler() -> BackgroundScheduler:
    """Create the application scheduler with an immediate interval job."""
    _summary_shutdown.clear()
    scheduler = BackgroundScheduler()
    scheduler.add_job(dashboard.cleanup, 'interval', minutes=5,
                      id='dashboard-retention', coalesce=True, max_instances=1)
    if COLLECTION_MODE == 'resilient':
        from app.ingest.storage import retain_recent
        scheduler.add_job(run_requested_summaries, 'interval', seconds=10,
                          next_run_time=datetime.now(), id='requested-summaries',
                          coalesce=True, max_instances=1)
        scheduler.add_job(retain_recent, 'interval', minutes=5,
                          next_run_time=datetime.now(), id='news-retention',
                          coalesce=True, max_instances=1)
        return scheduler
    scheduler.add_job(
        run_pipeline,
        "interval",
        minutes=REFRESH_INTERVAL_MINUTES,
        next_run_time=datetime.now(),
        id=PIPELINE_JOB_ID,
        replace_existing=True,
        coalesce=True,
        max_instances=1,
    )
    return scheduler
