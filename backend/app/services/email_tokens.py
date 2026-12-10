"""Single-use links sent by e-mail: password reset (an hour) and address verification (3 days).

The token itself (32 random bytes) only travels in the letter; the database keeps its SHA-256,
so a leaked copy of the database opens nothing. A new link of a kind replaces the older ones,
and a link is deleted the moment it is used."""
import hashlib
import secrets
from datetime import datetime, timedelta, timezone
from typing import Optional

from sqlmodel import Session, delete, select

from app.models.user import EmailToken, User

TTL = {"reset": timedelta(hours=1), "verify": timedelta(days=3)}


def _hash(token: str) -> str:
    return hashlib.sha256(token.encode()).hexdigest()


def _aware(moment: datetime) -> datetime:
    # Postgres "timestamp without time zone" and SQLite give the UTC time back without a zone
    return moment if moment.tzinfo else moment.replace(tzinfo=timezone.utc)


def drop(session: Session, user_id: int, purpose: str):
    session.exec(delete(EmailToken).where(EmailToken.user_id == user_id, EmailToken.purpose == purpose))


def issue(session: Session, user: User, purpose: str) -> str:
    """A new link for this user; the older links of the same kind stop working. Commits."""
    now = datetime.now(timezone.utc).replace(tzinfo=None)   # stored as UTC without a zone
    drop(session, user.id, purpose)
    # expired links of every user go along the way: the table never grows
    session.exec(delete(EmailToken).where(EmailToken.expires_at < now))
    token = secrets.token_urlsafe(32)
    session.add(EmailToken(user_id=user.id, purpose=purpose, token_hash=_hash(token),
                           expires_at=now + TTL[purpose]))
    session.commit()
    return token


def consume(session: Session, token: str, purpose: str) -> Optional[User]:
    """The user the link belongs to, or None (unknown, expired, already used or of another
    kind). A valid link is deleted, so it works once; the caller commits."""
    if not token or len(token) > 128:
        return None
    row = session.exec(select(EmailToken).where(EmailToken.token_hash == _hash(token))).first()
    if row is None or row.purpose != purpose:
        return None
    session.delete(row)
    if _aware(row.expires_at) < datetime.now(timezone.utc):
        session.commit()
        return None
    return session.get(User, row.user_id)
