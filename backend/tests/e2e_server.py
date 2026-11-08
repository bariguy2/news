"""Isolated real API server used by the frontend Playwright flow."""

from contextlib import asynccontextmanager
import os
from pathlib import Path
import sys
import tempfile
import time

import uvicorn


BACKEND_DIR = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(BACKEND_DIR))

from app import db  # noqa: E402
from app.operator_auth import password_hash
from app.summarize.service import Generation


TEMP_DIR = tempfile.TemporaryDirectory()
# Public test-only credential, used solely by this isolated fixture server.
os.environ['NEWS_ADMIN_PASSWORD_HASH'] = password_hash('dashboard-browser-fixture')
db.DB_PATH = Path(TEMP_DIR.name) / "news.db"
db.DATABASE_URL = None
db.init_db()

with db.get_conn() as conn:
    feed_id = conn.execute("SELECT id FROM feeds ORDER BY id LIMIT 1").fetchone()[0]
    conn.executemany(
        """
        INSERT INTO articles (
            id, feed_id, url, title, source, category, published_at, fetched_at,
            raw_excerpt, extracted_text, extraction_ok, summary_facts,
            summary_impact, summary_status
        ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, 'done')
        """,
        (
            # Dedicated activity article: opening it must not mark the reading
            # flow's article 1 as read or suppress its first-open animation.
            (
                9003,
                feed_id,
                "https://example.com/activity-story",
                "Activity measurement story",
                "Activity Source",
                "World",
                "2026-07-05T10:00:00+00:00",
                "2026-07-05T10:00:00+00:00",
                "Activity measurement fixture.",
                "Private activity fixture text",
                1,
                "Activity facts are visible in the browser.",
                "Activity impact is visible in the browser.",
            ),
            (
                1,
                feed_id,
                "https://example.com/original-story",
                "Browser-tested technology story",
                "Browser Source",
                "Tech",
                "2026-07-06T10:00:00+00:00",
                "2026-07-06T10:00:00+00:00",
                "An artificial intelligence report for browser verification.",
                "Private full text",
                1,
                "The verified facts are visible in the browser.",
                "The impact explanation is visually distinct and available.",
            ),
            (
                2,
                feed_id,
                "https://example.com/world-story",
                "Filtered world story",
                "Another Source",
                "World",
                "2026-07-05T10:00:00+00:00",
                "2026-07-05T10:00:00+00:00",
                "Private excerpt",
                "Private full text",
                1,
                "World facts.",
                "World impact.",
            ),
        ),
    )
    conn.execute(
        """
        INSERT INTO articles (
            id, feed_id, url, title, source, category, published_at, fetched_at,
            raw_excerpt, summary_status
        ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, 'pending')
        """,
        (
            3, feed_id, "https://example.com/pending-story",
            "Technology story awaiting a summary", "Pending Source", "Tech",
            "2026-07-07T10:00:00+00:00", "2026-07-07T10:00:00+00:00",
            "Artificial intelligence research awaiting a summary.",
        ),
    )
    conn.execute(
        """
        INSERT INTO articles (
            id, feed_id, url, title, source, category, published_at, fetched_at,
            raw_excerpt, summary_status
        ) VALUES (4, ?, 'https://example.com/choose-story',
            'Technology story you can choose', 'Choice Source', 'Tech',
            '2026-07-08T10:00:00+00:00', '2026-07-08T10:00:00+00:00',
            'Private choice excerpt about artificial intelligence', 'unrequested')
        """,
        (feed_id,),
    )
    # The real API must apply saved details to unsummarized source text across
    # every category, rather than depending on model output or browser filtering.
    for offset, (category, title, excerpt) in enumerate((
        ('Business', 'Selected banking update', 'Central banks announce new lending rules.'),
        ('Business', 'Unrelated movie update', 'A film studio announces a sequel.'),
        ('Sports', 'Selected Raptors update', 'Raptors beat the Celtics in overtime.'),
        ('Sports', 'Unrelated Lakers update', 'Lakers win their NBA game.'),
        ('Sports', 'Unrelated tennis update', 'Wimbledon opens this week.'),
        ('Tech', 'Selected security update', 'Ransomware targets company computers.'),
        ('Tech', 'Unrelated gaming update', 'Nintendo announces a new game.'),
        ('World', 'Selected Asia update', 'Japan announces an election.'),
        ('World', 'Unrelated Europe update', 'France announces an election.'),
        ('Science', 'Selected physics update', 'CERN reports a quantum experiment.'),
        ('Science', 'Unrelated medicine update', 'A cancer therapy enters clinical trials.'),
    )):
        article_id = 101 + offset
        conn.execute('''INSERT INTO articles
            (id, feed_id, url, title, source, category, published_at, fetched_at, raw_excerpt, summary_status)
            VALUES (?, ?, ?, ?, 'Interest Source', ?, '2026-07-01', '2026-07-01', ?, 'unrequested')''',
            (article_id, feed_id, f'https://example.com/interest-{article_id}', title, category, excerpt))

from app.main import app  # noqa: E402
from app.routes import preferences as preferences_routes  # noqa: E402
import app.scheduler as pipeline  # noqa: E402


preferences_routes.run_pipeline = lambda: None
# Exercise the real request route, coordinator, database writes and polling,
# while keeping external extraction/model calls deterministic for browser CI.
pipeline.extract_full_text = lambda url: (url, True)


summary_attempts = {}


def controlled_summary(text, *, on_progress=None, style=None):
    summary_attempts[text] = summary_attempts.get(text, 0) + 1
    # Exercise real per-article tracking while controlling the external model.
    if text.endswith('/choose-story'):
        for percent in (18, 43, 72):
            if on_progress:
                on_progress('summarizing', percent)
            time.sleep(2)
    if on_progress:
        on_progress('saving', 99)
    if summary_attempts[text] > 1:
        facts, impact = 'Regenerated facts are ready.', 'Regenerated impact is ready.'
    else:
        facts, impact = 'Requested facts are ready.', 'Requested impact is ready.'
    if style and style.format in ('bullets', 'mixed'):
        facts = '- ' + facts
    if style and style.format == 'bullets':
        impact = '- ' + impact
    return Generation(facts, impact, 'fixture', 'test', 'v3-styles', 'hash')


pipeline.summarize_text = controlled_summary


@asynccontextmanager
async def isolated_lifespan(_app):
    db.init_db()
    yield


app.router.lifespan_context = isolated_lifespan


if __name__ == "__main__":
    port = int(os.environ.get("NEWS_E2E_BACKEND_PORT", "8000"))
    uvicorn.run(app, host="127.0.0.1", port=port, log_level="warning")
