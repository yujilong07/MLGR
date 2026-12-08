from datetime import datetime
from typing import Annotated, Optional

from pydantic import BaseModel, ConfigDict, Field

from app.services.profiles import ProfileData


class ProfileIn(BaseModel):
    name: Annotated[str, Field(min_length=1, max_length=200)]
    data: ProfileData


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
