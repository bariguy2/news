"""Operator diagnostics and isolated, resumable collection observations.

Examples (from backend):
  .venv/bin/python -m app.ingest.manage verify --output ../.run/feeds.json
  .venv/bin/python -m app.ingest.manage health
  .venv/bin/python -m app.ingest.manage observe --database /tmp/news-observe.db --seconds 180
"""

import argparse
import asyncio
from collections import Counter
from datetime import UTC, datetime, timedelta
import json
from pathlib import Path
import time

import httpx
import trafilatura

from app.ingest.catalog import SOURCES
from app.ingest.http import FeedHTTP, download_document


async def extract_sample(client, url):
    """A bounded live extraction check; return counts, never persist full text."""
    try:
        body = await download_document(client, url)
        text = await asyncio.to_thread(trafilatura.extract, body, include_comments=False, favor_recall=True)
        count = len((text or '').strip())
        return {'ok': count >= 200, 'characters': count}
    except Exception as exc:
        return {'ok': False, 'reason': type(exc).__name__}


async def verify(sources, *, extract=False):
    slots = asyncio.Semaphore(8)
    async with httpx.AsyncClient(timeout=httpx.Timeout(10, connect=5),
                                 headers={'User-Agent': 'NewsBriefing/1.0 RSS reader'}) as client:
        transport = FeedHTTP(client)
        async def one(source):
            async with slots:
                started = time.monotonic()
                result = await transport.fetch(source)
                row = dict(key=source['key'], name=source['name'], category=source['category'],
                           url=source['url'], effective_url=result.effective_url,
                           outcome=result.outcome, status=result.status,
                           entries=result.parsed_count, seconds=round(time.monotonic() - started, 3),
                           bytes=result.bytes_received, availability='unknown',
                           sample_titles=[e.get('title') for e in result.entries[:3]])
                if extract and result.entries and result.entries[0].get('link'):
                    row['extraction'] = await extract_sample(client, result.entries[0]['link'])
                return row
        return {'checked_at': datetime.now(UTC).isoformat(), 'sources': await asyncio.gather(*(one(s) for s in sources))}


def health():
    from app import db
    with db.get_conn() as conn:
        sources = [dict(r) for r in conn.execute('''SELECT f.id, f.name, f.category, f.publisher_key,
            f.regions, f.enabled, s.next_fetch_at, s.last_attempt_at, s.last_success_at,
            s.failure_count, s.error_code, s.http_status, s.cooldown_until FROM feeds f
            LEFT JOIN feed_fetch_state s ON f.id = s.feed_id ORDER BY f.category, f.name''').fetchall()]
        runs = [dict(r) for r in conn.execute('''SELECT feed_id, COUNT(*) AS attempts,
            SUM(bytes_received) AS bytes_received, SUM(inserted_count) AS inserted,
            SUM(duplicate_count) AS duplicates, SUM(rejected_count) AS rejected,
            SUM(changed_count) AS changed FROM feed_fetch_runs GROUP BY feed_id''').fetchall()]
        coverage = [dict(r) for r in conn.execute('''SELECT d.category,
            COUNT(DISTINCT d.article_id) AS articles, COUNT(DISTINCT f.publisher_key) AS publishers
            FROM article_discoveries d JOIN feeds f ON d.feed_id = f.id GROUP BY d.category''').fetchall()]
        article_count = conn.execute('SELECT COUNT(*) AS total FROM articles').fetchone()['total']
        timings = [dict(r) for r in conn.execute('SELECT started_at, committed_at, outcome FROM feed_fetch_runs').fetchall()]
        aged = conn.execute("SELECT COUNT(*) AS total FROM articles WHERE summary_status = 'pending' AND COALESCE(published_at,fetched_at) < ?",
                            ((datetime.now(UTC) - timedelta(hours=48)).isoformat(),)).fetchone()['total']
    seconds = sorted((datetime.fromisoformat(r['committed_at']) - datetime.fromisoformat(r['started_at'])).total_seconds()
                     for r in timings if r['committed_at'])
    durations = {'count': len(seconds), 'median': seconds[len(seconds)//2] if seconds else None,
                 'p95': seconds[min(len(seconds)-1, int(len(seconds)*.95))] if seconds else None,
                 'max': max(seconds, default=None), 'unknown_count': len(timings) - len(seconds)}
    return {'observed_at': datetime.now(UTC).isoformat(), 'sources': sources, 'runs': runs,
            'coverage': coverage, 'articles': article_count, 'aged_pending': aged,
            'outcomes': dict(Counter(r['outcome'] for r in timings)),
            'fetch_to_commit_seconds': durations,
            'source_availability': 'unknown; these durations are not source-to-feed latency',
            'ui_visibility': 'not measured by this command'}


async def observe(path, seconds, categories, resume):
    from app import db
    from app.ingest.collector import Collector
    from app.ingest.storage import retain_recent
    path = path.resolve()
    if path == db.DB_PATH.resolve() or (path.exists() and not resume):
        raise ValueError('Use a separate observation database; existing files require --resume')
    db.DATABASE_URL = None
    db.DB_PATH = path
    db.init_db()
    with db.get_conn() as conn:
        conn.execute('UPDATE preferences SET selected_categories = ?, onboarded = 1', (json.dumps(categories),))
    # Observation never processes AI, including positive operator auto limits.
    import app.ingest.collector as module
    module.AUTO_SUMMARY_LIMIT = 0
    collector = Collector()
    try:
        await collector.start()
        end = time.monotonic() + seconds
        while time.monotonic() < end:
            await asyncio.sleep(min(30, max(0, end - time.monotonic())))
            await asyncio.to_thread(retain_recent)
    finally:
        await collector.stop()
    return health()


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    sub = parser.add_subparsers(dest='command', required=True)
    check = sub.add_parser('verify')
    check.add_argument('--catalog', type=Path)
    check.add_argument('--extract-sample', action='store_true')
    check.add_argument('--output', type=Path)
    report = sub.add_parser('health')
    report.add_argument('--output', type=Path)
    watch = sub.add_parser('observe')
    watch.add_argument('--database', type=Path, required=True)
    watch.add_argument('--seconds', type=float, default=180)
    watch.add_argument('--categories', default='World,Tech,Sports,Business,Science')
    watch.add_argument('--resume', action='store_true')
    watch.add_argument('--output', type=Path)
    args = parser.parse_args()
    if args.command == 'verify':
        sources = json.loads(args.catalog.read_text()) if args.catalog else SOURCES
        result = asyncio.run(verify(sources, extract=args.extract_sample))
    elif args.command == 'observe':
        if args.seconds <= 0:
            parser.error('--seconds must be positive')
        categories = [s.strip() for s in args.categories.split(',') if s.strip()]
        if not set(categories) <= {s['category'] for s in SOURCES}:
            parser.error('Unknown category')
        result = asyncio.run(observe(args.database, args.seconds, categories, args.resume))
    else:
        from dotenv import load_dotenv
        load_dotenv(Path(__file__).resolve().parents[2] / '.env', override=False)
        # config might already be imported by transport clients; load only the DB
        # selector here, never echo its value.
        import os
        from app import db
        db.DATABASE_URL = os.environ.get('DATABASE_URL')
        result = health()
    output = json.dumps(result, indent=2) + '\n'
    if args.output:
        args.output.parent.mkdir(parents=True, exist_ok=True)
        args.output.write_text(output)
        print(f'Report written to {args.output}')
    else:
        print(output)
    if args.command == 'verify' and any(s['outcome'] not in ('ok', 'not_modified') for s in result['sources']):
        return 1
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
