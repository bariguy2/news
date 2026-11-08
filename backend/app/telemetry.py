"""Bounded, metadata-only operational logging. Never format arbitrary messages."""

from contextlib import contextmanager
from contextvars import ContextVar
from asyncio import CancelledError
from datetime import UTC, datetime
import json
import logging
from logging.handlers import RotatingFileHandler
import os
from pathlib import Path
import re
import sys
from time import monotonic
from uuid import uuid4

_context = ContextVar('news_log_context', default={})
_logger = logging.getLogger('app.events')
_fields = frozenset('request_id operation_id article_id feed_id run_id attempt_id attempt '
                    'provider outcome stage elapsed_ms status inserted duplicate rejected changed '
                    'retry_seconds pending count mode error_type route method slow'.split())
_symbol = re.compile(r'^[a-zA-Z0-9_.:/{}+-]{1,120}$')


def operation_id():
    return _context.get().get('operation_id')


@contextmanager
def log_context(**fields):
    token = _context.set({**_context.get(), **fields})
    try:
        yield
    finally:
        _context.reset(token)


def event(name, *, level=logging.INFO, exc_info=False, **fields):
    """Diagnostics must never change the result of a business operation."""
    try:
        _logger.log(level, name, exc_info=exc_info, extra={'news_event': name,
                                      'news_fields': {**_context.get(), **fields}})
    except Exception:
        pass


@contextmanager
def timed(stage, *, quiet=False, **fields):
    started = monotonic()
    try:
        yield
    except BaseException as exc:
        cancelled = isinstance(exc, CancelledError)
        event('stage_finished', level=logging.INFO if cancelled else logging.ERROR,
              exc_info=not cancelled, stage=stage, outcome='cancelled' if cancelled else 'failed',
              error_type=type(exc).__name__, elapsed_ms=int((monotonic() - started) * 1000), **fields)
        raise
    else:
        elapsed = int((monotonic() - started) * 1000)
        level = logging.WARNING if quiet and elapsed >= 1000 else logging.DEBUG if quiet else logging.INFO
        event('stage_finished', level=level, stage=stage, outcome='ok',
              elapsed_ms=elapsed, **fields)
        if operation_id() and stage in ('extraction', 'generation', 'summary_commit'):
            from app.dashboard_store import timing
            timing(operation_id(), stage, elapsed)


class SafeFormatter(logging.Formatter):
    def format(self, record):
        # Third-party messages, exception messages, arguments and traceback source
        # lines can include URLs, headers, SQL parameters or article content.
        name = getattr(record, 'news_event', None)
        data = dict(time=datetime.fromtimestamp(record.created, UTC).isoformat(),
                    level=record.levelname,
                    event=name if isinstance(name, str) and _symbol.fullmatch(name) else 'library_log')
        if name is None:
            data['logger'] = record.name if _symbol.fullmatch(record.name) else 'external'
            data['line'] = record.lineno
        for key, value in getattr(record, 'news_fields', {}).items():
            if key in _fields and (type(value) in (int, bool) or
                                  isinstance(value, str) and _symbol.fullmatch(value)):
                data[key] = value
        if record.exc_info and record.exc_info[0]:
            data['error_type'] = record.exc_info[0].__name__
            # Locations only: no locals, message, filename paths or source text.
            frames, tb = [], record.exc_info[2]
            while tb is not None and len(frames) < 12:
                frames.append({'function': tb.tb_frame.f_code.co_name, 'line': tb.tb_lineno})
                tb = tb.tb_next
            data['frames'] = frames
        return json.dumps(data, ensure_ascii=True)


class SafeRotatingHandler(RotatingFileHandler):
    _failure_reported = False

    def handleError(self, record):
        # Logging's default implementation prints the failed record and arguments.
        # Use a fixed notice instead; a full/unwritable disk must not stop workers.
        if not self._failure_reported:
            self._failure_reported = True
            try:
                sys.stderr.write('Backend log write failed; check log storage.\n')
            except Exception:
                pass


def make_handler():
    """Uvicorn dictConfig factory, also usable by operator CLIs."""
    from dotenv import load_dotenv
    root = Path(__file__).resolve().parents[1]
    load_dotenv(root / '.env', override=False)
    level = os.getenv('NEWS_LOG_LEVEL', 'INFO').upper()
    if level not in ('DEBUG', 'INFO', 'WARNING', 'ERROR'):
        level = 'INFO'
    try:
        path = Path(os.getenv('NEWS_LOG_FILE', str(root.parent / 'logs' / 'backend.log')))
        path.parent.mkdir(parents=True, exist_ok=True)
        handler = SafeRotatingHandler(path, maxBytes=5 * 1024 * 1024, backupCount=5,
                                      encoding='utf-8')
    except (OSError, ValueError):
        # Avoid an unlimited fallback stream when file storage is unavailable.
        try:
            sys.stderr.write('Backend logging unavailable; check NEWS_LOG_FILE and permissions.\n')
        except Exception:
            pass
        handler = logging.NullHandler()
    handler.setFormatter(SafeFormatter())
    handler.setLevel(level)
    return handler


class RequestLoggingMiddleware:
    """ASGI logging measures response completion, excluding background summary work."""
    def __init__(self, app):
        self.app = app

    async def __call__(self, scope, receive, send):
        if scope['type'] != 'http':
            return await self.app(scope, receive, send)
        started = monotonic()
        status = 500
        finished = False
        request_id = uuid4().hex  # Never trust or log a caller-supplied header.

        def record(outcome, error_type=None):
            elapsed = int((monotonic() - started) * 1000)
            route = getattr(scope.get('route'), 'path', 'unmatched')
            level = (logging.ERROR if status >= 500 or outcome == 'failed' else
                     logging.WARNING if status >= 400 or elapsed >= 1000 else logging.DEBUG)
            event('http_request', level=level, route=route, method=scope.get('method'),
                  status=status, elapsed_ms=elapsed, slow=elapsed >= 1000,
                  outcome=outcome, error_type=error_type)

        async def observed_send(message):
            nonlocal status, finished
            if message['type'] == 'http.response.start':
                status = message['status']
                message = {**message, 'headers': [*message.get('headers', []),
                                                 (b'x-request-id', request_id.encode())]}
            await send(message)
            if message['type'] == 'http.response.body' and not message.get('more_body', False):
                finished = True
                record('completed')

        with log_context(request_id=request_id):
            try:
                await self.app(scope, receive, observed_send)
            except BaseException as exc:
                if not finished:
                    record('failed', type(exc).__name__)
                else:
                    event('background_failed', level=logging.ERROR, error_type=type(exc).__name__)
                raise
