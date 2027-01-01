"""FastAPI application entry point."""

from contextlib import asynccontextmanager
import asyncio

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware

from app.config import FRONTEND_ORIGIN, COLLECTION_MODE
from app.ingest.collector import Collector
from app.db import close_pool, init_db, open_pool
from app.feed_cache import invalidate_feed
from app.routes.admin import router as admin_router
from app.routes.articles import router as articles_router
from app.routes.archive import router as archive_router
from app.routes.preferences import router as preferences_router
from app.routes.operator import router as operator_router
from app.activity import router as activity_router
from app.routes.bookmarks import router as bookmarks_router
from app.routes.chat import router as chat_router
from app.scheduler import create_scheduler, stop_summary_dispatch
from app.telemetry import RequestLoggingMiddleware, event, timed


@asynccontextmanager
async def lifespan(app: FastAPI):
    """Initialize durable state and own the background scheduler lifecycle."""
    invalidate_feed()
    event('backend_starting', mode=COLLECTION_MODE)
    with timed('database_open'):
        await asyncio.to_thread(open_pool)
    try:
        with timed('database_initialize'):
            init_db()
        scheduler = create_scheduler()
        scheduler.start()
        app.state.scheduler = scheduler
        collector = Collector() if COLLECTION_MODE == 'resilient' else None
        app.state.collector = collector
        try:
            if collector:
                await collector.start()
            event('backend_ready', mode=COLLECTION_MODE)
            yield
        finally:
            event('backend_stopping')
            stop_summary_dispatch()
            try:
                if collector:
                    await collector.stop()
            finally:
                app.state.collector = None
                await asyncio.to_thread(scheduler.shutdown)
    finally:
        await asyncio.to_thread(close_pool)
        event('backend_stopped')


app = FastAPI(title="News Aggregator API", lifespan=lifespan)
app.add_middleware(RequestLoggingMiddleware)
app.add_middleware(
    CORSMiddleware,
    allow_origins=[FRONTEND_ORIGIN],
    allow_methods=["*"],
    allow_headers=["*"],
    allow_credentials=True,
)
app.include_router(admin_router)
app.include_router(articles_router)
app.include_router(archive_router)
app.include_router(preferences_router)
app.include_router(operator_router)
app.include_router(activity_router)
app.include_router(bookmarks_router)
app.include_router(chat_router)
