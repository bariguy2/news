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
from app.routes.preferences import router as preferences_router
from app.scheduler import create_scheduler, stop_summary_dispatch


@asynccontextmanager
async def lifespan(app: FastAPI):
    """Initialize durable state and own the background scheduler lifecycle."""
    invalidate_feed()
    await asyncio.to_thread(open_pool)
    try:
        init_db()
        scheduler = create_scheduler()
        scheduler.start()
        app.state.scheduler = scheduler
        collector = Collector() if COLLECTION_MODE == 'resilient' else None
        app.state.collector = collector
        try:
            if collector:
                await collector.start()
            yield
        finally:
            stop_summary_dispatch()
            try:
                if collector:
                    await collector.stop()
            finally:
                app.state.collector = None
                await asyncio.to_thread(scheduler.shutdown)
    finally:
        await asyncio.to_thread(close_pool)


app = FastAPI(title="News Aggregator API", lifespan=lifespan)
app.add_middleware(
    CORSMiddleware,
    allow_origins=[FRONTEND_ORIGIN],
    allow_methods=["*"],
    allow_headers=["*"],
)
app.include_router(admin_router)
app.include_router(articles_router)
app.include_router(preferences_router)
