"""Administrative API routes, including manual refresh."""

from typing import Literal

from fastapi import APIRouter, BackgroundTasks, Depends, Request
from pydantic import BaseModel

from app.accounts import AccountDependency, preference_row, require_account
from app.db import get_conn
from app.ingest.schedule import get_schedule, parse_categories
from app.scheduler import run_pipeline


router = APIRouter(prefix="/api", tags=["admin"], dependencies=[Depends(require_account)])


class CollectionStatus(BaseModel):
    status: Literal['fetching', 'idle', 'unavailable']


@router.get('/collection-status', response_model=CollectionStatus)
def collection_status(request: Request, account: AccountDependency = None) -> dict[str, str]:
    """Report selected-source work without initiating a fetch or exposing URLs."""
    collector = getattr(request.app.state, 'collector', None)
    if collector is None or collector.task is None or collector.task.done():
        return {'status': 'unavailable'}
    inflight = collector.inflight.copy()
    schedule = get_schedule()
    if account is None:
        selected_ids = schedule.selected_ids()
    else:
        with get_conn() as conn:
            preferences = preference_row(conn, account)
        categories = parse_categories(preferences['selected_categories']) if preferences else []
        selected_ids = schedule.selected_ids(categories)
    # Due sources include the queue before the collector's next tick. The helper
    # respects retry schedules and shared publisher cooldowns on both databases.
    fetching = bool(selected_ids & inflight) or any(row['id'] in selected_ids for row in schedule.due_sources())
    return {'status': 'fetching' if fetching else 'idle'}


@router.post("/refresh")
def refresh(background_tasks: BackgroundTasks) -> dict[str, str]:
    """Queue a pipeline run after returning the HTTP response."""
    background_tasks.add_task(run_pipeline)
    return {"status": "started"}
