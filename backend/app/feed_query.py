"""PostgreSQL feed selection: transfer page contents, not the whole backlog.

Derived text uses the Python reference matchers, including HTML visibility and
Unicode normalization. Only missing/changed inputs are fetched to rebuild it.
No SQL function, extension, external cache, or model call is required.
"""

from datetime import UTC, datetime
import json

from app.interests import source_text
from app.ranking import diversify_bands, normalized, ranking_terms


PUBLIC_COLUMNS = ('id, title, source, category, published_at, url, summary_status, '
                  'read_at, original_opened_at')
# Length prefixes keep arbitrary source strings unambiguous. This checksum is
# only an internal change detector, never a security or article identity hash.
SOURCE_HASH = """md5(length(title)::text || ':' || title ||
    length(COALESCE(raw_excerpt, ''))::text || ':' || COALESCE(raw_excerpt, '') ||
    ':' || COALESCE(published_at, ''))"""
FEATURE_VERSION = '1:'


def refresh_features(conn, where, parameters):
    """Repair bounded batches once per new/edited article, inside the transaction.

Bulk updates also verify the original checksum, so a concurrent source edit
cannot label new text with features computed from old text.
"""
    while True:
        rows = conn.execute(f"""
            SELECT id, title, raw_excerpt, published_at, {SOURCE_HASH} AS input_hash
            FROM articles WHERE {' AND '.join(where)}
              AND feed_text_hash IS DISTINCT FROM (? || {SOURCE_HASH})
            ORDER BY id LIMIT 200
        """, (*parameters, FEATURE_VERSION)).fetchall()
        if not rows:
            return
        payload = []
        for row in rows:
            try:
                stamp = datetime.fromisoformat(row['published_at']) if row['published_at'] else None
                if stamp and stamp.tzinfo is None:
                    stamp = stamp.replace(tzinfo=UTC)
                epoch = stamp.timestamp() if stamp else None
            except (ValueError, TypeError, OverflowError, OSError):
                epoch = None
            payload.append(dict(
                id=row['id'], match_text=source_text(row),
                rank_text=' ' + normalized(row['title'] + ' ' + (row['raw_excerpt'] or '')) + ' ',
                epoch=epoch, input_hash=row['input_hash'],
            ))
        conn.execute(f"""
            UPDATE articles SET feed_match_text = inputs.match_text,
                feed_rank_text = inputs.rank_text, feed_published_epoch = inputs.epoch,
                feed_text_hash = ? || inputs.input_hash
            FROM jsonb_to_recordset(?::jsonb) AS inputs(
                id bigint, match_text text, rank_text text, epoch double precision, input_hash text)
            WHERE articles.id = inputs.id AND {SOURCE_HASH} = inputs.input_hash
        """, (FEATURE_VERSION, json.dumps(payload, allow_nan=False)))


def _contains(column, terms, parameters):
    if not terms:
        return 'FALSE'
    parameters.extend(terms)
    # strpos treats %, _, quotes and backslashes literally, unlike LIKE/regex.
    return '(' + ' OR '.join(f'strpos({column}, ?) > 0' for _ in terms) + ')'


def matching_categories(categories, filters):
    """The same OR rules as matching_article_categories, including discoveries."""
    parameters = []
    clauses = []
    if categories:
        clauses.append('c.category IN (' + ', '.join('?' for _ in categories) + ')')
        parameters.extend(categories)
    alternatives = []
    if filters:
        alternatives.append('c.category NOT IN (' + ', '.join('?' for _ in filters) + ')')
        parameters.extend(filters)
        for category, terms in filters.items():
            parameters.append(category)
            alternatives.append('(c.category = ? AND ' + _contains('a.feed_match_text', terms, parameters) + ')')
        clauses.append('(' + ' OR '.join(alternatives) + ')')
    predicate = ' AND '.join(clauses) or 'TRUE'
    return f"""JOIN LATERAL (
        SELECT array_agg(c.category) AS categories FROM (
            SELECT a.category UNION
            SELECT d.category FROM article_discoveries d WHERE d.article_id = a.id
        ) c WHERE {predicate}
    ) matching ON matching.categories IS NOT NULL""", parameters


def interest_score(interests):
    parameters = []
    scores = ['0']
    for category, (topics, teams) in ranking_terms(interests).items():
        parameters.append(category)
        team_match = _contains('a.feed_rank_text', [' ' + term + ' ' for term in teams], parameters)
        topic_match = _contains('a.feed_rank_text', [' ' + term + ' ' for term in topics], parameters)
        scores.append(f'''CASE WHEN ? = ANY(matching.categories) THEN
            CASE WHEN {team_match} THEN 2 WHEN {topic_match} THEN 1 ELSE 0 END
            ELSE 0 END''')
    return 'GREATEST(' + ', '.join(scores) + ')', parameters


def select_articles(conn, where, parameters, categories, filters, interests, sort, order, limit, *, now=None):
    """Return at most limit article bodies, with no full discovery-map download."""
    if filters or sort == 'briefing':
        refresh_features(conn, where, parameters)
    membership, membership_parameters = matching_categories(categories, filters)
    if sort != 'briefing':
        return [dict(row) for row in conn.execute(f"""
            SELECT {', '.join('a.' + c.strip() for c in PUBLIC_COLUMNS.split(','))}, a.raw_excerpt
            FROM articles a {membership} WHERE a.id IN (
                SELECT id FROM articles WHERE {' AND '.join(where)}
            ) ORDER BY {order} LIMIT ?
        """, (*membership_parameters, *parameters, limit)).fetchall()]

    score, score_parameters = interest_score(interests)
    now = now or datetime.now(UTC)
    # A publisher cannot supply more than limit results. Keeping its best limit
    # in EACH band preserves the greedy diversity algorithm, even for a sparse
    # feed with one publisher. Never cap before matching or use an arbitrary
    # newest-N shortlist, which could lose an older high-interest story.
    candidates = conn.execute(f"""
        WITH scored AS (
            SELECT a.id, COALESCE(f.publisher_key, a.source) AS publisher_key,
                a.feed_published_epoch AS epoch,
                CASE WHEN a.feed_published_epoch IS NULL THEN 5
                     WHEN a.feed_published_epoch > ? - 7200 THEN 0
                     WHEN a.feed_published_epoch > ? - 21600 THEN 1
                     WHEN a.feed_published_epoch > ? - 86400 THEN 2
                     WHEN a.feed_published_epoch > ? - 172800 THEN 3 ELSE 4 END AS band,
                {score} AS score
            FROM articles a LEFT JOIN feeds f ON f.id = a.feed_id
            {membership}
            WHERE a.id IN (SELECT id FROM articles WHERE {' AND '.join(where)})
        ), numbered AS (
            SELECT *, row_number() OVER (PARTITION BY band, publisher_key
                ORDER BY score DESC, epoch DESC NULLS LAST, id DESC) AS publisher_position
            FROM scored
        )
        SELECT id, publisher_key, band FROM numbered WHERE publisher_position <= ?
        ORDER BY band, score DESC, epoch DESC NULLS LAST, id DESC
    """, (*(now.timestamp(),) * 4, *score_parameters, *membership_parameters, *parameters, limit)).fetchall()
    bands = {}
    for row in candidates:
        bands.setdefault(row['band'], []).append(dict(row))
    selected = diversify_bands(bands, limit)
    if not selected:
        return []
    ids = [row['id'] for row in selected]
    rows = conn.execute(f"""
        SELECT {PUBLIC_COLUMNS}, raw_excerpt FROM articles
        WHERE id IN ({', '.join('?' for _ in ids)})
    """, ids).fetchall()
    by_id = {row['id']: dict(row) for row in rows}
    return [by_id[article_id] for article_id in ids if article_id in by_id]


def select_publishers(conn, categories, filters):
    """Only publisher names leave PostgreSQL, with the same saved-interest rules."""
    where = ["summary_status IN ('unrequested', 'pending', 'done', 'failed')",
             'EXISTS (SELECT 1 FROM feeds WHERE feeds.name = articles.source AND enabled = 1)']
    if filters:
        refresh_features(conn, where, ())
    membership, parameters = matching_categories(categories, filters)
    return [row['source'] for row in conn.execute(f"""
        SELECT DISTINCT a.source FROM articles a {membership}
        WHERE a.id IN (SELECT id FROM articles WHERE {' AND '.join(where)})
    """, parameters).fetchall()]
