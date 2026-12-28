"""Application configuration shared by backend modules."""

import os
from pathlib import Path


PROJECT_ROOT = Path(__file__).resolve().parents[2]
DB_PATH = PROJECT_ROOT / "data" / "news.db"
DATABASE_URL = os.environ.get("DATABASE_URL")
DB_POOL_MAX_SIZE = int(os.environ.get("DB_POOL_MAX_SIZE", "4"))
if DB_POOL_MAX_SIZE < 1:
    raise ValueError("DB_POOL_MAX_SIZE must be at least 1")
AUTH_MODE = os.environ.get("AUTH_MODE", "local")
SUPABASE_AUTH_URL = os.environ.get("SUPABASE_AUTH_URL", "").rstrip("/")
SUPABASE_PUBLISHABLE_KEY = os.environ.get("SUPABASE_PUBLISHABLE_KEY", "")
if AUTH_MODE not in ("local", "supabase"):
    raise ValueError("AUTH_MODE must be local or supabase")
if AUTH_MODE == "supabase" and (
    not SUPABASE_AUTH_URL.startswith("https://") or not SUPABASE_PUBLISHABLE_KEY
):
    raise ValueError("Supabase authentication requires an HTTPS URL and publishable key")
REFRESH_INTERVAL_MINUTES = 30
RECENCY_WINDOW_HOURS = 48
ARCHIVE_DAYS = 30
PIPELINE_CONCURRENCY = max(1, min(8, int(os.environ.get("PIPELINE_CONCURRENCY", "3"))))
AUTO_SUMMARY_LIMIT = max(0, int(os.environ.get("AUTO_SUMMARY_LIMIT", "0")))
FRONTEND_ORIGIN = os.environ.get("FRONTEND_ORIGIN", "http://localhost:5173")
COLLECTION_MODE = os.environ.get('COLLECTION_MODE', 'resilient')
if COLLECTION_MODE not in ('resilient', 'legacy'):
    raise ValueError('COLLECTION_MODE must be resilient or legacy')
COLLECTION_CONCURRENCY = max(1, min(16, int(os.environ.get('COLLECTION_CONCURRENCY', '8'))))
COLLECTION_TICK_SECONDS = 10
