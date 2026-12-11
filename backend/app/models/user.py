from sqlmodel import SQLModel, Field
from datetime import datetime, timezone
from typing import Any, Optional
from sqlalchemy import Column, JSON


def _now():
    return datetime.now(timezone.utc)


class User(SQLModel,table = True):
    id: Optional[int] = Field(default = None, primary_key = True)
    email: str = Field(unique=True, index=True)
    username : str = Field(unique=True, index=True)
    hashed_password: str
    created_at: datetime = Field(default_factory=_now)
    # "Мої дані": institution, group, name ... prefilled into every new report
    profile: Optional[Any] = Field(default=None, sa_column=Column(JSON))
    # set when the owner opens the link sent to the address (or resets the password by e-mail)
    email_verified_at: Optional[datetime] = None
    # in every session token; a password reset raises it, so tokens issued before stop working
    token_version: int = Field(default=0, sa_column_kwargs={"server_default": "0"})


class EmailToken(SQLModel, table=True):
    """A single-use link sent by e-mail. Only the SHA-256 of the token is stored: someone who
    reads the database cannot use the links that are still valid."""
    id: Optional[int] = Field(default=None, primary_key=True)
    user_id: int = Field(foreign_key="user.id", index=True)
    purpose: str = Field(max_length=16)          # "reset" | "verify"
    token_hash: str = Field(max_length=64, unique=True, index=True)
    expires_at: datetime
    created_at: datetime = Field(default_factory=_now)
