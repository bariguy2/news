"""Local operator authentication. No reader accounts or persistent credentials."""

from collections import deque
import getpass
import hashlib
import hmac
import ipaddress
import os
import secrets
from threading import Lock
from time import monotonic
from urllib.parse import urlsplit

from fastapi import HTTPException, Request

from app.config import FRONTEND_ORIGIN

COOKIE = 'news_operator'
_lock = Lock()
_sessions = {}
_attempts = deque()


def password_hash(password, salt=None):
    salt = salt or secrets.token_hex(16)
    digest = hashlib.scrypt(password.encode(), salt=bytes.fromhex(salt), n=16384, r=8, p=1).hex()
    return f'scrypt${salt}${digest}'


def local_only(request: Request):
    def loopback(value):
        address = ipaddress.ip_address(value)
        if isinstance(address, ipaddress.IPv6Address) and address.ipv4_mapped:
            address = address.ipv4_mapped
        return address.is_loopback
    try:
        local = loopback(request.client.host)
        peer = request.headers.get('x-news-proxy-peer')
        if peer:
            local = local and loopback(peer)
    except (ValueError, AttributeError):
        local = False
    if not local or request.url.hostname not in ('localhost', '127.0.0.1', '::1'):
        raise HTTPException(403, 'Local access only')


def same_origin(request: Request):
    local_only(request)
    origin = request.headers.get('origin', '')
    allowed = {FRONTEND_ORIGIN, str(request.base_url).rstrip('/')}
    if origin not in allowed or urlsplit(origin).hostname not in ('localhost', '127.0.0.1', '::1'):
        raise HTTPException(403, 'Origin rejected')


def login(password):
    configured = os.getenv('NEWS_ADMIN_PASSWORD_HASH', '')
    if not configured:
        raise HTTPException(503, 'Set NEWS_ADMIN_PASSWORD_HASH to enable operator access')
    now = monotonic()
    with _lock:
        while _attempts and _attempts[0] < now - 60:
            _attempts.popleft()
        if len(_attempts) >= 5:
            raise HTTPException(429, 'Wait a minute before trying again')
        _attempts.append(now)
    try:
        scheme, salt, digest = configured.split('$')
        valid = scheme == 'scrypt' and hmac.compare_digest(password_hash(password, salt), configured)
    except (ValueError, TypeError):
        valid = False
    if not valid:
        raise HTTPException(401, 'Invalid password')
    token, csrf = secrets.token_urlsafe(32), secrets.token_urlsafe(32)
    with _lock:
        for key in list(_sessions):
            if _sessions[key]['expires'] <= now:
                del _sessions[key]
        if len(_sessions) >= 16:
            del _sessions[next(iter(_sessions))]
        _sessions[token] = dict(csrf=csrf, expires=now + 8 * 3600, credential=configured)
    return token, csrf


def require_operator(request: Request):
    local_only(request)
    with _lock:
        session = _sessions.get(request.cookies.get(COOKIE))
        if (not session or session['expires'] <= monotonic()
                or session['credential'] != os.getenv('NEWS_ADMIN_PASSWORD_HASH')):
            raise HTTPException(401, 'Operator sign-in required')
        session = dict(session)
    if request.method != 'GET':
        same_origin(request)
        if not hmac.compare_digest(request.headers.get('x-csrf-token', ''), session['csrf']):
            raise HTTPException(403, 'Invalid action token')
    return session


def logout(request):
    with _lock:
        _sessions.pop(request.cookies.get(COOKIE), None)


if __name__ == '__main__':
    password = getpass.getpass('New operator password (at least 12 characters): ')
    if len(password) < 12 or password != getpass.getpass('Confirm password: '):
        raise SystemExit('Passwords must match and contain at least 12 characters.')
    print('NEWS_ADMIN_PASSWORD_HASH=' + password_hash(password))
