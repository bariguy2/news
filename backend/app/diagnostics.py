"""Read-only operator reports. No startup, migrations, collection or model calls."""

import argparse
from contextlib import contextmanager
from datetime import UTC, date, datetime, timedelta
import json
from pathlib import Path
import sqlite3

from dotenv import load_dotenv


@contextmanager
def readonly_connection():
    from app import db
    if db.DATABASE_URL:
        import psycopg
        with psycopg.connect(**db._connection_options(), autocommit=True) as raw, raw.transaction():
            raw.execute('SET TRANSACTION ISOLATION LEVEL REPEATABLE READ READ ONLY')
            raw.execute('SET LOCAL search_path TO news, public')
            raw.execute("SET LOCAL statement_timeout = '5s'")
            raw.execute("SET LOCAL lock_timeout = '1s'")
            yield db.PostgresConnection(raw)
    else:
        # mode=ro refuses a missing database; do not call the creating get_conn().
        conn = sqlite3.connect(db.DB_PATH.resolve().as_uri() + '?mode=ro', uri=True, timeout=1)
        conn.row_factory = sqlite3.Row
        conn.execute('PRAGMA query_only = ON')
        from time import monotonic
        deadline = monotonic() + 5
        conn.set_progress_handler(lambda: int(monotonic() > deadline), 1000)
        try:
            conn.execute('BEGIN')
            yield conn
        finally:
            conn.close()


def health(conn):
    from app.ingest.schedule import parse_categories
    now = datetime.now(UTC)
    since = (now - timedelta(hours=24)).isoformat()
    preferences = conn.execute('SELECT selected_categories FROM preferences WHERE id = 1').fetchone()
    selected = set(parse_categories(preferences['selected_categories'] if preferences else '[]'))
    sources = [dict(row) for row in conn.execute('''SELECT f.id AS feed_id, f.name, f.category, f.enabled,
        s.last_success_at, s.last_attempt_at, s.next_fetch_at, s.failure_count,
        s.error_code, s.http_status, s.cooldown_until
        FROM feeds f LEFT JOIN feed_fetch_state s ON s.feed_id = f.id
        ORDER BY f.id LIMIT 201''').fetchall()]
    for source in sources:
        source['selected'] = bool(source['enabled'] and source['category'] in selected)
    statuses = {row['summary_status']: row['total'] for row in conn.execute('''
        SELECT summary_status, COUNT(*) AS total FROM articles GROUP BY summary_status''').fetchall()}
    pending = [row['id'] for row in conn.execute('''SELECT id FROM articles
        WHERE summary_status = 'pending' ORDER BY id LIMIT 20''').fetchall()]
    attempts = [dict(row) for row in conn.execute('''SELECT id AS attempt_id, status,
        elapsed_ms, created_at FROM ai_attempts WHERE created_at >= ?
        AND status != 'success' ORDER BY created_at DESC, id DESC LIMIT 20''', (since,)).fetchall()]
    runs = [dict(row) for row in conn.execute('''SELECT id AS run_id, feed_id, outcome,
        http_status, started_at FROM feed_fetch_runs WHERE started_at >= ?
        AND outcome NOT IN ('ok', 'not_modified')
        ORDER BY started_at DESC, id DESC LIMIT 20''', (since,)).fetchall()]
    recent = conn.execute('''SELECT started_at, committed_at FROM feed_fetch_runs
        WHERE started_at >= ? ORDER BY started_at DESC, id DESC LIMIT 200''', (since,)).fetchall()
    durations = []
    for row in recent:
        try:
            seconds = (datetime.fromisoformat(row['committed_at']) -
                       datetime.fromisoformat(row['started_at'])).total_seconds()
            if seconds >= 0:
                durations.append(round(seconds * 1000))
        except (TypeError, ValueError):
            pass
    durations.sort()
    return dict(observed_at=now.isoformat(), sources=sources[:200], sources_truncated=len(sources) > 200,
                article_status_counts=statuses, pending_article_sample=pending,
                recent_ai_non_success=attempts, recent_feed_failures=runs,
                fetch_to_commit_ms=dict(sample_count=len(recent), known_count=len(durations),
                    median=durations[len(durations) // 2] if durations else None,
                    maximum=max(durations, default=None)),
                limits=dict(window_hours=24, recent_failures=20, timing_runs=200),
                worker_liveness='unknown: this report reads stored state only',
                queue_wait='unknown in this report: measured queue timing is in the operator dashboard',
                source_to_feed_latency='unknown: source availability is not measured')


def explain(conn, article_id, *, category=None, publisher=None, published_on=None,
            published_from=None, published_to=None, q=None):
    from app.ingest.schedule import parse_categories
    from app.interests import build_interest_filters, matches_interests, source_text
    row = conn.execute('''SELECT id, title, source, category, raw_excerpt, published_at,
        summary_status FROM articles WHERE id = ?''', (article_id,)).fetchone()
    if row is None:
        return dict(article_id=article_id, found=False, eligible=False, reasons=['article_not_stored'])
    preferences = conn.execute('SELECT selected_categories, focused_interests FROM preferences WHERE id = 1').fetchone()
    categories = set(category) if category is not None else set(parse_categories(
        preferences['selected_categories'] if preferences else '[]'))
    filters = build_interest_filters(preferences['focused_interests']) if preferences else {}
    memberships = {row['category']} | {r['category'] for r in conn.execute(
        'SELECT DISTINCT category FROM article_discoveries WHERE article_id = ?', (article_id,)).fetchall()}
    selected = memberships & categories
    reasons = []
    if row['summary_status'] not in ('unrequested', 'pending', 'done', 'failed'):
        reasons.append('unsupported_article_status')
    if not categories:
        reasons.append('no_categories_selected')
    elif not selected:
        reasons.append('category_not_selected')
    elif not any(matches_interests({'category': cat}, filters, text=source_text(row)) for cat in selected):
        reasons.append('detailed_interests_not_matched')
    # Match database LOWER/LIKE/date semantics, including SQLite's ASCII LOWER,
    # rather than using Python casefold and accidentally disagreeing with the API.
    conditions = []
    if publisher and publisher.strip():
        conditions.append(('publisher_not_matched', 'LOWER(source) = LOWER(?)', [publisher.strip()]))
    for value, operator in ((published_on, '='), (published_from, '>='), (published_to, '<=')):
        if value:
            conditions.append(('publication_date_not_matched', f'SUBSTR(published_at, 1, 10) {operator} ?', [value.isoformat()]))
    if q and q.strip():
        pattern = '%' + q.strip().replace('!', '!!').replace('%', '!%').replace('_', '!_') + '%'
        fields = ('title', 'source', 'category', 'raw_excerpt', 'summary_facts', 'summary_impact')
        predicate = '(' + ' OR '.join(f"LOWER(COALESCE({field}, '')) LIKE LOWER(?) ESCAPE '!'" for field in fields) + ')'
        conditions.append(('search_not_matched', predicate, [pattern] * len(fields)))
    for reason, predicate, params in conditions:
        if conn.execute(f'SELECT id FROM articles WHERE id = ? AND {predicate}', [article_id, *params]).fetchone() is None:
            if reason not in reasons:
                reasons.append(reason)
    return dict(article_id=article_id, found=True, eligible=not reasons,
                reasons=reasons or ['passes_filters'],
                scope='saved feed categories and supplied filters; ordering, page limit and browser state not assessed')


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    sub = parser.add_subparsers(dest='command', required=True)
    sub.add_parser('health')
    article = sub.add_parser('explain')
    article.add_argument('article_id', type=int)
    article.add_argument('--category', action='append', help='Repeat to override saved categories')
    article.add_argument('--publisher')
    article.add_argument('--published-on', type=date.fromisoformat)
    article.add_argument('--published-from', type=date.fromisoformat)
    article.add_argument('--published-to', type=date.fromisoformat)
    article.add_argument('--q')
    args = parser.parse_args(argv)
    if args.command == 'explain' and args.published_from and args.published_to and args.published_from > args.published_to:
        parser.error('Start date must be on or before end date')
    load_dotenv(Path(__file__).resolve().parents[1] / '.env', override=False)
    try:
        with readonly_connection() as conn:
            if args.command == 'health':
                report = health(conn)
            else:
                options = vars(args).copy()
                del options['command']
                report = explain(conn, **options)
        print(json.dumps(report, indent=2))
        return 0
    except Exception:
        # No connection strings, query parameters or driver exception messages.
        print(json.dumps({'error': 'diagnostics_unavailable',
                          'hint': 'Check configuration and an existing initialized database.'}))
        return 1


if __name__ == '__main__':
    raise SystemExit(main())
