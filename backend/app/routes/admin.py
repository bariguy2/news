"""Administrative API routes, including manual refresh."""

from typing import Literal

from fastapi import APIRouter, BackgroundTasks, Request
from pydantic import BaseModel

from app.ingest.schedule import get_schedule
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
    schedule = get_schedule()
    # Due sources include the queue before the collector's next tick. The helper
    # respects retry schedules and shared publisher cooldowns on both databases.
    fetching = bool(schedule.selected_ids() & inflight) or bool(schedule.due_sources())
    return {'status': 'fetching' if fetching else 'idle'}


@router.post("/refresh")
def refresh(background_tasks: BackgroundTasks) -> dict[str, str]:
    """Queue a pipeline run after returning the HTTP response."""
    background_tasks.add_task(run_pipeline)
    return {"status": "started"}
