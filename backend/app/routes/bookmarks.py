"""Account-owned bookmarks, retained independently of the rotating feed."""

from datetime import UTC, datetime
from uuid import uuid4

from fastapi import APIRouter, Depends, Query
from pydantic import BaseModel, Field, HttpUrl, TypeAdapter, field_validator

from app import db
from app.accounts import Account, require_account

router = APIRouter(prefix="/api/bookmarks", tags=["bookmarks"])


def bookmark_owner(account: Account | None = Depends(require_account)):
    if account:
        return account.id
    # Explicit local development mode retains a single shared database bookmark list.
    with db.get_conn() as conn:
        row = conn.execute("""
            INSERT INTO accounts (id, issuer, subject, created_at)
            VALUES (?, 'local', 'default', ?)
            ON CONFLICT(issuer, subject) DO UPDATE SET subject = excluded.subject RETURNING id
        """, (str(uuid4()), datetime.now(UTC).isoformat())).fetchone()
        return row["id"]


class BookmarkInput(BaseModel):
    url: str = Field(min_length=1, max_length=8192)
    title: str = Field(min_length=1, max_length=2000)
    source: str = Field(min_length=1, max_length=200)

    @field_validator("url")
    @classmethod
    def no_embedded_credentials(cls, value):
        parsed = TypeAdapter(HttpUrl).validate_python(value)
        if parsed.username or parsed.password:
            raise ValueError("Article URLs cannot contain credentials")
        return value


class Bookmark(BaseModel):
    url: str
    title: str
    source: str
    saved_at: str


@router.get("", response_model=list[Bookmark])
def list_bookmarks(owner: str = Depends(bookmark_owner)):
    with db.get_conn() as conn:
        return [dict(row) for row in conn.execute("""
            SELECT article_url AS url, title, source, saved_at FROM bookmarks
            WHERE account_id = ? ORDER BY saved_at DESC, article_url
        """, (owner,)).fetchall()]


@router.put("", response_model=Bookmark)
def save_bookmark(bookmark: BookmarkInput, owner: str = Depends(bookmark_owner)):
    with db.get_conn() as conn:
        row = conn.execute("""
            INSERT INTO bookmarks(account_id, article_url, title, source, saved_at)
            VALUES (?, ?, ?, ?, ?)
            ON CONFLICT(account_id, article_url) DO UPDATE
            SET title = excluded.title, source = excluded.source
            RETURNING article_url AS url, title, source, saved_at
        """, (owner, str(bookmark.url), bookmark.title, bookmark.source, datetime.now(UTC).isoformat())).fetchone()
        return dict(row)


@router.delete("")
def delete_bookmark(url: str = Query(min_length=1, max_length=8192), owner: str = Depends(bookmark_owner)):
    with db.get_conn() as conn:
        conn.execute("DELETE FROM bookmarks WHERE account_id = ? AND article_url = ?", (owner, url))
    return {"status": "removed"}
