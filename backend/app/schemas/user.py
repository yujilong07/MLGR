from pydantic import AfterValidator, BaseModel, EmailStr, Field
from datetime import datetime
from typing import Annotated, Literal, Optional

Short = Annotated[str, Field(max_length=500)]


Lang = Literal["uk", "en", "it"]


def _password_min_length(v: str) -> str:
    if len(v) < 8:
        raise ValueError("Пароль має містити щонайменше 8 символів")
    return v


# bcrypt only looks at the first 72 bytes anyway
Password = Annotated[str, Field(max_length=128), AfterValidator(_password_min_length)]


class UserCreate(BaseModel):
    username: Optional[Annotated[str, Field(max_length=50)]] = None
    email: EmailStr
    password: Password
    # the interface language: the verification letter is written in it
    lang: Optional[Lang] = None


class ForgotRequest(BaseModel):
    email: Annotated[str, Field(max_length=320)]
    lang: Optional[Lang] = None


class ResetRequest(BaseModel):
    token: Annotated[str, Field(max_length=128)]
    password: Password


class LinkToken(BaseModel):
    token: Annotated[str, Field(max_length=128)]


class ResendRequest(BaseModel):
    lang: Optional[Lang] = None


class LoginRequest(BaseModel):
    email: Annotated[str, Field(max_length=320)]
    password: Annotated[str, Field(max_length=1024)]


class UserResponse(BaseModel):
    id: int
    username: str
    email: str
    created_at: datetime
    email_verified: bool = False

    class Config:
        from_attributes = True

    @classmethod
    def of(cls, user) -> "UserResponse":
        return cls(id=user.id, username=user.username, email=user.email, created_at=user.created_at,
                   email_verified=user.email_verified_at is not None)


class MeResponse(UserResponse):
    # False until BREVO_API_KEY is set: no letters can be sent, so nothing is asked of the user
    mail_enabled: bool = False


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
