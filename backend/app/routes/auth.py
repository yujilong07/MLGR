import structlog
from fastapi import APIRouter, Depends, HTTPException, Request, status
from sqlmodel import Session, func, select
from app.database import get_session
from app.models.user import User
from app.schemas.user import UserCreate, UserResponse, AuthResponse, LoginRequest, Profile
from app.services.auth_service import (
    hash_password, verify_password, create_access_token, create_stream_token, get_current_user, oauth2_scheme,
)
from app.services.cache_service import set_cached
from app.services import login_guard
from app.limiter import limiter, everyone, get_user_email
from app.security import mask_email

logger = structlog.get_logger().bind(service="auth")

auth_router = APIRouter()

# Plain `def` routes (thread pool): database calls and bcrypt (~0.25 s of CPU per hash)
# must not block the event loop.


def _free_username(session: Session, base: str) -> str:
    """ivan, ivan2, ivan3 ... — the username is made from the email and the user never sees
    it, so ivan@gmail.com and ivan@ukr.net must both be able to register."""
    base = base or "user"
    taken = set(session.exec(select(User.username).where(User.username.startswith(base))).all())
    if base not in taken:
        return base
    n = 2
    while f"{base}{n}" in taken:
        n += 1
    return f"{base}{n}"


# Every registration costs ~0.25 s of CPU (bcrypt) and a row in the database: per address,
# plus a cap for the whole service that no number of addresses gets around. A class
# registering together behind one school / university address still fits.
@auth_router.post('/register', response_model=AuthResponse, status_code=status.HTTP_201_CREATED)
@limiter.limit("10/minute;50/hour")
@limiter.limit("30/minute", key_func=everyone)
def create_user(request: Request, user_data: UserCreate, session: Session = Depends(get_session)):
    email = user_data.email.strip().lower()
    if session.exec(select(User).where(func.lower(User.email) == email)).first():
        logger.warning("register_conflict", email=mask_email(email), reason="email_taken")
        raise HTTPException(status_code=status.HTTP_409_CONFLICT,
                            detail="Акаунт з такою поштою вже існує — увійдіть")
    if user_data.username:
        if session.exec(select(User).where(User.username == user_data.username)).first():
            logger.warning("register_conflict", username=user_data.username, reason="username_taken")
            raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail="Таке ім'я користувача вже зайняте")
        effective_username = user_data.username
    else:
        effective_username = _free_username(session, email.split('@')[0])
    new_user = User(
        username=effective_username,
        email=email,
        hashed_password=hash_password(user_data.password)
    )
    session.add(new_user)
    session.commit()
    session.refresh(new_user)
    access_token = create_access_token(data={"email": new_user.email})
    logger.info("user_registered", user_id=new_user.id, email=mask_email(new_user.email))
    return AuthResponse(
        access_token=access_token,
        token_type="bearer",
        user=UserResponse.model_validate(new_user),
    )


@auth_router.post('/login', response_model=AuthResponse, status_code=status.HTTP_200_OK)
@limiter.limit("5/minute")
def login(request: Request, body: LoginRequest, session: Session = Depends(get_session)):
    credential = body.email.strip()
    if login_guard.is_locked(credential):
        logger.warning("login_locked", credential=mask_email(credential))
        raise HTTPException(status_code=status.HTTP_429_TOO_MANY_REQUESTS,
                            detail="Забагато невдалих спроб входу — спробуйте через 15 хвилин")
    user = session.exec(
        select(User).where((func.lower(User.email) == credential.lower()) | (User.username == credential))
    ).first()
    if not user or not verify_password(body.password, user.hashed_password):
        login_guard.record_failure(credential)
        logger.warning("login_failed", credential=mask_email(credential), reason="no_user" if not user else "bad_password")
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="Неправильна пошта або пароль")
    login_guard.clear(credential)
    access_token = create_access_token(data={"email": user.email})
    logger.info("user_logged_in", user_id=user.id)
    return AuthResponse(
        access_token=access_token,
        token_type="bearer",
        user=UserResponse.model_validate(user),
    )


@auth_router.delete('/logout', status_code=status.HTTP_204_NO_CONTENT)
def logout(current_user: User = Depends(get_current_user), token: str = Depends(oauth2_scheme)):
    set_cached(f"blacklist:{token}", "1", ttl=3600)
    logger.info("user_logged_out", user_id=current_user.id)
    return None


@auth_router.post('/stream-token')
@limiter.limit("60/minute", key_func=get_user_email)
def stream_token(request: Request, current_user: User = Depends(get_current_user)):
    """A one-minute token for EventSource URLs (see auth_service.create_stream_token)."""
    return {"token": create_stream_token(current_user.email)}


@auth_router.get('/profile', response_model=Profile)
def get_profile(current_user: User = Depends(get_current_user)):
    return Profile(**(current_user.profile or {}))


@auth_router.put('/profile', response_model=Profile)
def put_profile(body: Profile, current_user: User = Depends(get_current_user),
                      session: Session = Depends(get_session)):
    """Replaces "Мої дані" — the defaults every new report starts with."""
    current_user.profile = body.model_dump(exclude_none=True)
    session.add(current_user)
    session.commit()
    session.refresh(current_user)
    return Profile(**current_user.profile)
