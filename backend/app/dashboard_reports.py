"""Read-only, bounded operator reporting. Missing samples are never zero latency."""

from datetime import datetime, timedelta

from app import diagnostics
from app.dashboard_store import INSTANCE, now, reporting_status
from app.feed_cache import FeedCache
from app.summarize.settings import allowance
from app.activity import enabled as activity_enabled

cache = FeedCache(ttl=5, max_entries=3)


def worker_status(row, stamp):
    if row is None or row['instance'] != INSTANCE:
        return {'state': 'unknown', 'last_checkpoint': row['observed_at'] if row else None}
    age = (stamp - datetime.fromisoformat(row['observed_at'])).total_seconds()
    # A summary can legitimately outlast its dispatch interval. This is a
    # checkpoint, not proof of attention or progress inside a provider request.
    threshold = (90 if row['name'] == 'collector' else 1200) if row['state'] == 'running' else 60
    state = 'unknown' if age < 0 else 'stale' if age > threshold else row['state']
    return {'state': state, 'last_checkpoint': row['observed_at'], 'age_seconds': max(0, round(age))}


def build(days):
    stamp = now()
    since = (stamp - timedelta(days=days - 1)).date().isoformat()
    with diagnostics.readonly_connection() as conn:
        report = diagnostics.health(conn)
        workers = {r['name']: dict(r) for r in conn.execute('SELECT * FROM dashboard_workers').fetchall()}
        report['workers'] = {name: worker_status(workers.get(name), stamp) for name in ('collector', 'summaries')}
        totals = [dict(r) for r in conn.execute('''SELECT day, metric, SUM(samples) AS samples, SUM(total) AS total
            FROM dashboard_totals WHERE day >= ? AND day <= ? GROUP BY day, metric ORDER BY day, metric''',
            (since, stamp.date().isoformat())).fetchall()]
        metrics = {}
        for row in totals:
            item = metrics.setdefault(row['metric'], {'samples': 0, 'total': 0})
            item['samples'] += row['samples']
            item['total'] += row['total']
        for name in ('queue_ms', 'extraction_ms', 'generation_ms', 'summary_commit_ms', 'fetch_ms'):
            item = metrics.setdefault(name, {'samples': 0, 'total': 0})
            item['average_ms'] = round(item['total'] / item['samples']) if item['samples'] else None
        attempts = [dict(r) for r in conn.execute('''SELECT scope, status, COUNT(*) AS attempts,
            SUM(charged_nano) AS estimated_nano FROM ai_attempts WHERE created_at >= ? AND created_at <= ?
            GROUP BY scope, status ORDER BY scope, status''', (since, stamp.isoformat())).fetchall()]
        budgets = []
        for scope in ('summary', 'evaluation'):
            row = conn.execute('SELECT used_nano FROM ai_budgets WHERE period=? AND scope=?',
                               (stamp.strftime('%Y-%m'), scope)).fetchone()
            used, limit = row['used_nano'] if row else 0, allowance(scope)
            budgets.append(dict(scope=scope, used_nano=used, limit_nano=limit, remaining_nano=max(0, limit-used)))
        queue = conn.execute('''SELECT COUNT(*) AS known, MIN(summary_requested_at) AS oldest
            FROM articles WHERE summary_status='pending' AND summary_requested_at IS NOT NULL''').fetchone()
        processing = conn.execute('''SELECT COUNT(*) AS total FROM dashboard_requests r
            JOIN articles a ON a.id=r.article_id WHERE a.summary_status='pending'
            AND (a.summary_request_id IS NULL OR r.cycle_id=a.summary_request_id)
            AND r.instance=? AND r.stage IN ('extracting', 'summarizing', 'saving') AND r.updated_at >= ?''',
            (INSTANCE, (stamp-timedelta(minutes=20)).isoformat())).fetchone()['total']
        stalled = conn.execute('''SELECT COUNT(*) AS total FROM dashboard_requests r
            JOIN articles a ON a.id=r.article_id WHERE a.summary_status='pending'
            AND (a.summary_request_id IS NULL OR r.cycle_id=a.summary_request_id)
            AND r.instance=? AND r.stage IN ('extracting', 'summarizing', 'saving') AND r.updated_at < ?''',
            (INSTANCE, (stamp-timedelta(minutes=20)).isoformat())).fetchone()['total']
        if stalled:
            report['workers']['summaries']['state'] = 'stale'
        failed = [r['id'] for r in conn.execute("SELECT id FROM articles WHERE summary_status='failed' ORDER BY id DESC LIMIT 20").fetchall()]
        active = conn.execute('''SELECT COUNT(*) AS total FROM activity_sessions
            WHERE has_activity=1 AND last_action_at >= ?''', ((stamp-timedelta(minutes=5)).isoformat(),)).fetchone()['total']
        viewing = [dict(r) for r in conn.execute('''SELECT t.subject AS version_id,
            SUM(CASE WHEN t.metric='view_ms' THEN t.total ELSE 0 END) AS milliseconds,
            SUM(CASE WHEN t.metric='measured_views' THEN t.samples ELSE 0 END) AS measured_views,
            MAX(v.article_id) AS article_id
            FROM dashboard_totals t LEFT JOIN summary_versions v ON v.id=t.subject
            WHERE t.day >= ? AND t.day <= ? AND t.metric IN ('view_ms', 'measured_views')
            GROUP BY t.subject ORDER BY milliseconds DESC, t.subject LIMIT 20''', (since, stamp.date().isoformat())).fetchall()]
        actions = [dict(r) for r in conn.execute('''SELECT kind, target, outcome, created_at
            FROM dashboard_actions ORDER BY created_at DESC LIMIT 20''').fetchall()]
        last_data = conn.execute('SELECT MAX(observed_at) AS at FROM dashboard_events').fetchone()['at']
    for source in report['sources']:
        if not source['enabled']:
            source['state'] = 'disabled'
        elif not source['selected']:
            source['state'] = 'inactive'
        elif source['failure_count']:
            source['state'] = 'degraded'
        elif source['cooldown_until'] and source['cooldown_until'] > stamp.isoformat():
            source['state'] = 'cooldown'
        elif not source['last_success_at'] or not source['next_fetch_at']:
            source['state'] = 'unknown'
        elif source['next_fetch_at'] < (stamp-timedelta(seconds=60)).isoformat():
            source['state'] = 'overdue'
        else:
            source['state'] = 'healthy'
    return {**report, 'observed_at': stamp.isoformat(), 'database': 'healthy',
            'window': {'days': days, 'from': since, 'timezone': 'UTC'},
            'series': totals, 'metrics': metrics, 'ai_attempts': attempts, 'budgets': budgets,
            'queue': {'oldest_request': queue['oldest'], 'known_requests': queue['known'],
                      'processing': processing,
                      'unknown_request_times': max(0, report['article_status_counts'].get('pending', 0)-queue['known'])},
            'failed_article_ids': failed, 'active_sessions': active, 'viewing': viewing,
            'actions': actions, 'activity_enabled': activity_enabled(),
            'telemetry_last_event': last_data}


def report(days):
    aggregates = cache.load(days, lambda: build(days))
    health = reporting_status()
    return {**aggregates, 'telemetry': health, 'telemetry_last_failure': health['last_failure_at']}
