from datetime import datetime
from typing import Annotated, Optional

from pydantic import BaseModel, ConfigDict, Field, field_validator

from app.services.profiles import ProfileData, upgrade


class ProfileIn(BaseModel):
    name: Annotated[str, Field(min_length=1, max_length=200)]
    data: ProfileData
    import_id: Optional[int] = None      # the uploaded methodology it was made from


class ProfileUpdate(BaseModel):
    name: Optional[Annotated[str, Field(min_length=1, max_length=200)]] = None
    data: Optional[ProfileData] = None


class ProfileOut(BaseModel):
    id: int
    name: str
    family: str
    data: dict
    updated_at: datetime

    model_config = ConfigDict(from_attributes=True)

    _upgraded = field_validator("data")(lambda cls, value: upgrade(value))


class ImportOut(BaseModel):
    """An uploaded methodology being read (services/methodology_import.py)."""
    id: int
    filename: str
    pages: int
    status: str
    stage: str
    parts_total: int
    parts_done: int
    title: str
    error: str
    profile: Optional[dict] = None
    profile_id: Optional[int] = None

    model_config = ConfigDict(from_attributes=True)

    _upgraded = field_validator("profile")(lambda cls, value: upgrade(value))
