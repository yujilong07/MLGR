import structlog
from passlib.context import CryptContext
from jose import JWTError, jwt
from datetime import datetime, timedelta, timezone
from app.config import settings
from app.database import get_session
from app.models.user import User
from fastapi.security import OAuth2PasswordBearer
from fastapi import Depends, HTTPException, status
from sqlmodel import Session, select

logger = structlog.get_logger().bind(service="auth")

oauth2_scheme = OAuth2PasswordBearer(tokenUrl="/auth/login")
pwd_context = CryptContext(schemes=["bcrypt"])
SECRET_KEY = settings.secret_key
ALGORITHM = "HS256"

def hash_password(password: str) -> str:
    return pwd_context.hash(password)

def verify_password(plain: str, hashed: str) -> bool:
    return pwd_context.verify(plain, hashed)

def create_access_token(data: dict, expires_delta: timedelta | None = None) -> str:
    to_encode = data.copy()
    if expires_delta:
        expire = datetime.now(timezone.utc) + expires_delta
    else:
        expire = datetime.now(timezone.utc) + timedelta(minutes=60)
    to_encode.update({"exp": expire})
    return jwt.encode(to_encode, SECRET_KEY, ALGORITHM)

# Streams (EventSource) cannot send an Authorization header, so the token travels in the URL
# and ends up in server and proxy logs. Streams therefore get their own token: valid for a
# minute, good only for opening a stream, refused everywhere else.
STREAM_SCOPE = "stream"
STREAM_TOKEN_TTL = timedelta(seconds=60)


def create_stream_token(email: str) -> str:
    return create_access_token({"email": email, "scope": STREAM_SCOPE}, STREAM_TOKEN_TTL)


def authenticate_token(token: str, session: Session, scope: str | None = None) -> User:
    """scope=None: a session token (API calls); scope=STREAM_SCOPE: a stream token (SSE)."""
    from app.services.cache_service import get_cached
    if get_cached(f"blacklist:{token}"):
        logger.warning("blacklisted_token_used")
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="Token has been revoked")
    try:
        payload = jwt.decode(token, SECRET_KEY, algorithms=[ALGORITHM])
        email = payload.get("email")
        if email is None or payload.get("scope") != scope:
            raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="Invalid token")
    except JWTError:
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="Invalid token")
    user = session.exec(select(User).where(User.email == email)).first()
    if not user:
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="Invalid token")
    return user


def get_current_user(
    token: str = Depends(oauth2_scheme),
    session: Session = Depends(get_session)
):
    return authenticate_token(token, session)