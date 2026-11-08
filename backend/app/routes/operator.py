"""Private local dashboard, deliberately separate from the legacy refresh API."""

import json
from copy import deepcopy
from typing import Literal
from uuid import UUID, uuid4

from fastapi import APIRouter, BackgroundTasks, Depends, HTTPException, Query, Request, Response
from pydantic import BaseModel, ConfigDict, Field

from app import db, dashboard_reports, dashboard_store, operator_auth
from app.feed_cache import invalidate_feed
from app.ingest.schedule import invalidate_schedule
from app.ingest.storage import schedule_refresh
from app.scheduler import run_requested_summaries

router = APIRouter(prefix='/api/operator', tags=['operator'])


class Login(BaseModel):
    password: str = Field(max_length=1024)


@router.post('/login', dependencies=[Depends(operator_auth.same_origin)])
def login(body: Login, request: Request, response: Response):
    token, csrf = operator_auth.login(body.password)
    response.set_cookie(operator_auth.COOKIE, token, httponly=True, samesite='strict',
                        secure=request.url.scheme == 'https', max_age=8*3600, path='/api/operator')
    response.headers['Cache-Control'] = 'no-store'
    return {'csrf': csrf}


@router.get('/session')
def session(response: Response, operator=Depends(operator_auth.require_operator)):
    response.headers['Cache-Control'] = 'no-store'
    return {'csrf': operator['csrf']}


@router.post('/logout', dependencies=[Depends(operator_auth.require_operator)])
def logout(request: Request, response: Response):
    operator_auth.logout(request)
    response.delete_cookie(operator_auth.COOKIE, path='/api/operator')
    return {'status': 'signed_out'}


@router.get('/report', dependencies=[Depends(operator_auth.require_operator)])
def report(request: Request, response: Response, days: int = Query(1, ge=1, le=30)):
    response.headers['Cache-Control'] = 'no-store'
    if days not in (1, 7, 30):
        raise HTTPException(422, 'Choose a 1, 7 or 30 day reporting window')
    try:
        result = deepcopy(dashboard_reports.report(days))
        collector = getattr(request.app.state, 'collector', None)
        if collector is not None and (collector.task is None or collector.task.done()):
            result['workers']['collector']['state'] = 'unavailable'
        scheduler = getattr(request.app.state, 'scheduler', None)
        if scheduler is not None and not scheduler.running:
            result['workers']['summaries']['state'] = 'unavailable'
        return result
    except Exception:
        raise HTTPException(503, 'Reporting unavailable; database or reporting query failed') from None


class Action(BaseModel):
    model_config = ConfigDict(extra='forbid')
    id: UUID
    kind: Literal['refresh_source', 'set_source_enabled', 'retry_failed']
    source_id: int | None = Field(default=None, gt=0)
    enabled: bool | None = None
    article_ids: list[int] = Field(default_factory=list, max_length=20)


@router.post('/actions', dependencies=[Depends(operator_auth.require_operator)])
def action(body: Action, background_tasks: BackgroundTasks):
    if body.kind == 'retry_failed':
        if not body.article_ids or any(i <= 0 for i in body.article_ids):
            raise HTTPException(422, 'Choose between one and twenty failed articles')
    elif body.source_id is None or (body.kind == 'set_source_enabled' and body.enabled is None):
        raise HTTPException(422, 'Choose a source and its requested state')
    target = json.dumps({'source': body.source_id, 'enabled': body.enabled,
                         'articles': sorted(set(body.article_ids))}, sort_keys=True)
    queued = []
    def write(conn):
        queued.clear()  # write_transaction may retry after a rolled-back attempt.
        inserted = conn.execute('''INSERT INTO dashboard_actions(id, kind, target, outcome, created_at)
            VALUES (?, ?, ?, 'accepted', ?) ON CONFLICT(id) DO NOTHING RETURNING id''',
            (str(body.id), body.kind, target, dashboard_store.now().isoformat())).fetchone()
        if not inserted:
            old = conn.execute('SELECT * FROM dashboard_actions WHERE id=?', (str(body.id),)).fetchone()
            if old['kind'] != body.kind or old['target'] != target:
                raise HTTPException(409, 'Action identity already used for another request')
            return old['outcome']
        if body.kind == 'retry_failed':
            for article_id in sorted(set(body.article_ids)):
                changed = conn.execute("""UPDATE articles SET summary_status='pending', summary_requested_at=?, summary_request_id=?
                    WHERE id=? AND summary_status='failed' RETURNING id""",
                    (dashboard_store.now().isoformat(), uuid4().hex, article_id)).fetchone()
                if changed:
                    queued.append(article_id)
            outcome = f'queued:{len(queued)}'
        else:
            if conn.execute('SELECT id FROM feeds WHERE id=?', (body.source_id,)).fetchone() is None:
                raise HTTPException(404, 'Source not found')
            if body.kind == 'set_source_enabled':
                conn.execute('UPDATE feeds SET enabled=? WHERE id=?', (int(body.enabled), body.source_id))
                outcome = 'enabled' if body.enabled else 'disabled'
            else:
                changed = schedule_refresh(conn, body.source_id)
                outcome = 'scheduled' if changed else 'unchanged:inactive_or_backoff_or_already_due'
        conn.execute('UPDATE dashboard_actions SET outcome=? WHERE id=?', (outcome, str(body.id)))
        return outcome
    outcome = db.write_transaction(write)
    invalidate_schedule()
    invalidate_feed()
    dashboard_reports.cache.invalidate()
    for article_id in set(queued):
        dashboard_store.requested(article_id)
    if queued:
        background_tasks.add_task(run_requested_summaries)
    return {'outcome': outcome}
