from pydantic import BaseModel, EmailStr, Field, field_validator
from datetime import datetime
from typing import Annotated, Literal, Optional

Short = Annotated[str, Field(max_length=500)]


class UserCreate(BaseModel):
    username: Optional[Annotated[str, Field(max_length=50)]] = None
    email: EmailStr
    # bcrypt only looks at the first 72 bytes anyway
    password: Annotated[str, Field(max_length=128)]

    @field_validator("password")
    @classmethod
    def password_min_length(cls, v: str) -> str:
        if len(v) < 8:
            raise ValueError("Пароль має містити щонайменше 8 символів")
        return v


class LoginRequest(BaseModel):
    email: Annotated[str, Field(max_length=320)]
    password: Annotated[str, Field(max_length=1024)]


class UserResponse(BaseModel):
    id: int
    username: str
    email: str
    created_at: datetime

    class Config:
        from_attributes = True


class Token(BaseModel):
    access_token: str
    token_type: str


class AuthResponse(BaseModel):
    access_token: str
    token_type: str
    user: UserResponse


class Profile(BaseModel):
    """Defaults for new reports ("Мої дані"); every field is optional."""
    level: Optional[Literal["university", "school"]] = None
    # defaults for new reports: document language and formatting standard
    language: Optional[Literal["uk", "en", "it"]] = None
    standard: Optional[Literal["dstu", "it", "intl"]] = None
    ministry: Optional[Short] = None
    institution: Optional[Short] = None
    city: Optional[Short] = None
    faculty: Optional[Short] = None
    department: Optional[Short] = None
    group: Optional[Short] = None
    student_name: Optional[Short] = None
    student_gender: Optional[Literal["m", "f"]] = None
