"""Resolve verified provider identities to application-owned account IDs."""

from dataclasses import dataclass
from datetime import UTC, datetime
from itertools import batched
from typing import Annotated
import uuid

import httpx
from fastapi import Depends, Header, HTTPException

from app import config, db


@dataclass(frozen=True)
class Account:
    id: str
    email: str


def require_account(authorization: str | None = Header(default=None)) -> Account | None:
    if config.AUTH_MODE == "local":
        return None
    if not authorization or not authorization.startswith("Bearer "):
        raise HTTPException(401, "Sign in to continue", headers={"WWW-Authenticate": "Bearer"})
    try:
        response = httpx.get(
            f"{config.SUPABASE_AUTH_URL}/auth/v1/user",
            headers={"Authorization": authorization, "apikey": config.SUPABASE_PUBLISHABLE_KEY},
            timeout=10,
        )
    except httpx.HTTPError:
        raise HTTPException(503, "Sign-in service is temporarily unavailable") from None
    if response.status_code in (401, 403):
        raise HTTPException(401, "Your session has expired. Sign in again")
    if response.status_code != 200:
        raise HTTPException(503, "Sign-in service is temporarily unavailable")
    try:
        user = response.json()
        subject = str(uuid.UUID(user["id"]))
        email = user["email"]
        if not user.get("email_confirmed_at"):
            raise HTTPException(403, "Confirm your email before continuing")
        if not isinstance(email, str):
            raise ValueError()
    except (KeyError, ValueError, TypeError):
        raise HTTPException(401, "Invalid sign-in response") from None
    issuer = f"{config.SUPABASE_AUTH_URL}/auth/v1"

    def resolve(conn):
        row = conn.execute("SELECT id FROM accounts WHERE issuer = ? AND subject = ?",
                           (issuer, subject)).fetchone()
        if row:
            return row["id"]
        account_id = str(uuid.uuid4())
        row = conn.execute("""
            INSERT INTO accounts (id, issuer, subject, created_at) VALUES (?, ?, ?, ?)
            ON CONFLICT(issuer, subject) DO UPDATE SET subject = excluded.subject
            RETURNING id
        """, (account_id, issuer, subject, datetime.now(UTC).isoformat())).fetchone()
        return row["id"]

    return Account(db.write_transaction(resolve), email)


AccountDependency = Annotated[Account | None, Depends(require_account)]


def preference_row(conn, account):
    if account is None:
        return conn.execute("SELECT * FROM preferences WHERE id = 1").fetchone()
    return conn.execute("SELECT * FROM account_preferences WHERE account_id = ?", (account.id,)).fetchone()


def article_state(conn, account, url):
    if account is None:
        return {}
    row = conn.execute("""
        SELECT read_at, original_opened_at FROM account_article_state
        WHERE account_id = ? AND article_url = ?
    """, (account.id, url)).fetchone()
    return dict(row) if row else {"read_at": None, "original_opened_at": None}


def article_states(conn, account, urls):
    states = {}
    for batch in batched(urls, 400):
        placeholders = ', '.join('?' for _ in batch)
        rows = conn.execute(f"""
            SELECT article_url, read_at, original_opened_at FROM account_article_state
            WHERE account_id = ? AND article_url IN ({placeholders})
        """, (account.id, *batch)).fetchall()
        states.update((row['article_url'], dict(row)) for row in rows)
    return states
