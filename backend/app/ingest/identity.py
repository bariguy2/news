"""Conservative URL identity: never infer that two publisher reports are one."""

from urllib.parse import unquote_plus, urlsplit, urlunsplit

TRACKING_KEYS = frozenset({
    'utm_source', 'utm_medium', 'utm_campaign', 'utm_term', 'utm_content',
    'utm_id', 'fbclid', 'gclid', 'mc_cid', 'mc_eid',
})


def canonical_url(value: str) -> str | None:
    try:
        parts = urlsplit(value.strip())
        if parts.scheme.lower() not in ('http', 'https') or not parts.hostname:
            return None
        if parts.username or parts.password or any(ord(c) < 33 for c in value):
            return None
        host = parts.hostname.lower().encode('idna').decode('ascii')
        if ':' in host:
            host = f'[{host}]'
        port = parts.port
        if port and (parts.scheme.lower(), port) not in (('http', 80), ('https', 443)):
            host += f':{port}'
        # Preserve spelling, order, duplicate keys, and unknown query semantics.
        query = '&'.join(part for part in parts.query.split('&')
                         if unquote_plus(part.split('=', 1)[0]).lower() not in TRACKING_KEYS)
        return urlunsplit((parts.scheme.lower(), host, parts.path or '/', query, ''))
    except (ValueError, UnicodeError):
        return None
