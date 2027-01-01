"""Validated read-only chat requests. The model never supplies result cards."""

from datetime import UTC, date, datetime, timedelta
from typing import Annotated, Literal

from pydantic import BaseModel, ConfigDict, Field, StringConstraints, TypeAdapter, model_validator

from app.accounts import preference_row
from app.config import ARCHIVE_DAYS
from app.db import get_conn
from app.ingest.schedule import parse_categories
from app.routes.articles import list_articles


class Intent(BaseModel):
    model_config = ConfigDict(extra='forbid')


class Answer(Intent):
    kind: Literal['answer']
    text: Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=8000)]


class Reference(Intent):
    kind: Literal['reference']
    position: int = Field(ge=1, le=500, strict=True)
    target: Literal['results', 'feed'] = 'results'


class ArticleAction(Intent):
    """A proposal only. The client binds positions to its own displayed cards."""
    kind: Literal['action']
    operation: Literal['save', 'remove', 'summarize']
    target: Literal['results', 'feed', 'last', 'saved']
    positions: list[Annotated[int, Field(strict=True, ge=1, le=500)]] = Field(min_length=1, max_length=5)

    @model_validator(mode='after')
    def valid_positions(self):
        if len(set(self.positions)) != len(self.positions) or (self.target == 'last' and self.positions != [1]):
            raise ValueError('Invalid selection')
        return self


class SavedArticles(Intent):
    kind: Literal['saved']


Term = Annotated[str, StringConstraints(strip_whitespace=True, max_length=200)]


class Search(Intent):
    kind: Literal['search']
    query: Term = ''
    publisher: Term = ''
    category: Term = ''
    day: date | None = None
    start: date | None = None
    end: date | None = None
    reading: Literal['all', 'read', 'unread'] = 'all'
    sort: Literal['recent', 'oldest', 'briefing'] = 'recent'
    limit: int = Field(default=5, ge=1, le=5, strict=True)


INTENT = TypeAdapter(Annotated[Answer | Reference | Search | ArticleAction | SavedArticles, Field(discriminator='kind')])


class Card(BaseModel):
    id: int
    title: str
    source: str
    published_at: str | None
    url: str
    original_opened_at: str | None
    summary_status: str


class ChatReply(BaseModel):
    reply: str
    articles: list[Card] | None = None
    search: Search | None = None
    reference: Reference | None = None
    proposal: ArticleAction | SavedArticles | None = None


def resolve(intent, account):
    if isinstance(intent, SavedArticles):
        return ChatReply(reply='Saved articles', proposal=intent)
    if isinstance(intent, ArticleAction):
        return ChatReply(reply='Review the selected articles.', proposal=intent)
    if isinstance(intent, Answer):
        return ChatReply(reply=intent.text)
    if isinstance(intent, Reference):
        return ChatReply(reply=f'Story {intent.position}', reference=intent)

    today = datetime.now(UTC).date()
    earliest = today - timedelta(days=ARCHIVE_DAYS)
    if (intent.day and (intent.start or intent.end)) or (intent.start and intent.end and intent.start > intent.end):
        return ChatReply(reply='Which publication date or date range should I search?', articles=[])
    if any(day and not earliest <= day <= today for day in (intent.day, intent.start, intent.end)):
        return ChatReply(reply=f'Choose a date from {earliest} through {today} (UTC).', articles=[])
    with get_conn() as conn:
        prefs = preference_row(conn, account)
        categories = parse_categories(prefs['selected_categories']) if prefs and prefs['onboarded'] else []
    if intent.category:
        categories = [name for name in categories if name.casefold() == intent.category.casefold()]
    if not categories:
        return ChatReply(reply='That search is outside your saved categories. Check Manage Interests in Profile.',
                         articles=[])

    # An open-ended range must still respect the calendar horizon.
    start = intent.start or (earliest if intent.end else None)
    end = intent.end or (today if intent.start else None)
    rows = list_articles(category=','.join(categories), limit=intent.limit, q=intent.query,
                         publisher=intent.publisher, sort=intent.sort, published_on=intent.day,
                         published_from=start, published_to=end, reading=intent.reading, account=account)
    cards = [Card.model_validate(row) for row in rows]
    period = str(intent.day) if intent.day else f'{start} to {end}' if start else 'recent'
    terms = [intent.query, intent.category, intent.publisher, period,
             intent.reading if intent.reading != 'all' else '', intent.sort if intent.sort != 'recent' else '']
    label = ' · '.join(term for term in terms if term)
    result = f'Showing {len(cards)} matching {"story" if len(cards) == 1 else "stories"}' if cards else 'No stored matches in your briefing'
    return ChatReply(reply=f'{result} — {label}.', articles=cards, search=intent)
