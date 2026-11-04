"""Administrative API routes, including manual refresh."""

from typing import Literal

from fastapi import APIRouter, BackgroundTasks, Request
from pydantic import BaseModel

from app.db import get_conn
from app.ingest.storage import due_sources, selected_categories
from app.scheduler import run_pipeline


router = APIRouter(prefix="/api", tags=["admin"])


class CollectionStatus(BaseModel):
    status: Literal['fetching', 'idle', 'unavailable']


@router.get('/collection-status', response_model=CollectionStatus)
def collection_status(request: Request) -> dict[str, str]:
    """Report selected-source work without initiating a fetch or exposing URLs."""
    collector = getattr(request.app.state, 'collector', None)
    if collector is None or collector.task is None or collector.task.done():
        return {'status': 'unavailable'}
    inflight = collector.inflight.copy()
    with get_conn() as conn:
        categories = selected_categories(conn)
        selected_ids = {row['id'] for row in conn.execute(
            'SELECT id, category FROM feeds WHERE enabled = 1'
        ).fetchall() if row['category'] in categories}
    # Due sources include the queue before the collector's next tick. The helper
    # respects retry schedules and shared publisher cooldowns on both databases.
    fetching = bool(selected_ids & inflight) or bool(due_sources())
    return {'status': 'fetching' if fetching else 'idle'}


@router.post("/refresh")
def refresh(background_tasks: BackgroundTasks) -> dict[str, str]:
    """Queue a pipeline run after returning the HTTP response."""
    background_tasks.add_task(run_pipeline)
    return {"status": "started"}
