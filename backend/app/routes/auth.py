from datetime import datetime, timezone

import structlog
from fastapi import APIRouter, BackgroundTasks, Depends, HTTPException, Request, status
from sqlmodel import Session, func, select
from app.database import get_session
from app.models.user import User
from app.schemas.user import (
    UserCreate, UserResponse, AuthResponse, LoginRequest, Profile, MeResponse,
    ForgotRequest, ResetRequest, LinkToken, ResendRequest,
)
from app.services.auth_service import (
    hash_password, verify_password, session_token, create_stream_token, get_current_user, oauth2_scheme,
)
from app.services.cache_service import set_cached
from app.services import cache_service, email_tokens, login_guard, mailer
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


def _signed_in(user: User) -> AuthResponse:
    return AuthResponse(access_token=session_token(user), token_type="bearer", user=UserResponse.of(user))


def _letter_lang(user: User, asked: str | None) -> str:
    return asked or (user.profile or {}).get("language") or "uk"


def _first_in(key: str, seconds: int) -> bool:
    """True for the first call within `seconds` (a Redis key with an expiry); Redis down: True."""
    try:
        return bool(cache_service.r.set(key, "1", ex=seconds, nx=True))
    except Exception:
        return True


def _no_mail():
    raise HTTPException(status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
                        detail="Надсилання листів ще не налаштоване — напишіть нам, і ми допоможемо")


# Every registration costs ~0.25 s of CPU (bcrypt) and a row in the database: per address,
# plus a cap for the whole service that no number of addresses gets around. A class
# registering together behind one school / university address still fits.
@auth_router.post('/register', response_model=AuthResponse, status_code=status.HTTP_201_CREATED)
@limiter.limit("10/minute;50/hour")
@limiter.limit("30/minute", key_func=everyone)
def create_user(request: Request, user_data: UserCreate, background: BackgroundTasks,
                session: Session = Depends(get_session)):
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
    logger.info("user_registered", user_id=new_user.id, email=mask_email(new_user.email))
    if mailer.enabled():
        token = email_tokens.issue(session, new_user, "verify")
        background.add_task(mailer.send, new_user.email, "verify", user_data.lang or "uk", token)
    return _signed_in(new_user)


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
    logger.info("user_logged_in", user_id=user.id)
    return _signed_in(user)


@auth_router.delete('/logout', status_code=status.HTTP_204_NO_CONTENT)
def logout(current_user: User = Depends(get_current_user), token: str = Depends(oauth2_scheme)):
    set_cached(f"blacklist:{token}", "1", ttl=3600)
    logger.info("user_logged_out", user_id=current_user.id)
    return None


@auth_router.post('/stream-token')
@limiter.limit("60/minute", key_func=get_user_email)
def stream_token(request: Request, current_user: User = Depends(get_current_user)):
    """A one-minute token for EventSource URLs (see auth_service.create_stream_token)."""
    return {"token": create_stream_token(current_user)}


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


@auth_router.get('/me', response_model=MeResponse)
def me(current_user: User = Depends(get_current_user)):
    return MeResponse(**UserResponse.of(current_user).model_dump(), mail_enabled=mailer.enabled())


# ── e-mail: password reset and address verification ────────────────────────
# The answer to "forgot password" is the same whether the address has an account or not, and
# the letter goes out after the response: neither the text nor the timing tells anyone which
# addresses are registered. One letter per address a minute; the IP and service-wide limits
# keep the form from being used to flood someone's inbox.
FORGOT_SENT = "Якщо акаунт з такою поштою є, ми надіслали на неї посилання для нового пароля"
BAD_LINK = "Посилання недійсне або застаріло — попросіть нове"


@auth_router.post('/password/forgot', status_code=status.HTTP_202_ACCEPTED)
@limiter.limit("5/minute;20/hour")
@limiter.limit("60/minute", key_func=everyone)
def forgot_password(request: Request, body: ForgotRequest, background: BackgroundTasks,
                    session: Session = Depends(get_session)):
    if not mailer.enabled():
        _no_mail()
    email = body.email.strip().lower()
    user = session.exec(select(User).where(func.lower(User.email) == email)).first()
    if user is None:
        logger.info("reset_requested", email=mask_email(email), found=False)
    elif _first_in(f"mailcool:reset:{user.id}", 60):
        token = email_tokens.issue(session, user, "reset")
        background.add_task(mailer.send, user.email, "reset", _letter_lang(user, body.lang), token)
        logger.info("reset_requested", user_id=user.id, found=True)
    return {"detail": FORGOT_SENT}


@auth_router.post('/password/reset', response_model=AuthResponse)
@limiter.limit("10/minute;30/hour")
def reset_password(request: Request, body: ResetRequest, session: Session = Depends(get_session)):
    """A new password from the link in the letter. Opening the letter proves the address is the
    user's, so it also counts as verified. Every session from before stops working (token_version),
    and the user is signed in with the new password."""
    user = email_tokens.consume(session, body.token, "reset")
    if user is None:
        session.commit()
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=BAD_LINK)
    user.hashed_password = hash_password(body.password)
    user.token_version = (user.token_version or 0) + 1
    if user.email_verified_at is None:
        user.email_verified_at = datetime.now(timezone.utc)
    # the address is proven now: older reset links and pending verification links go
    email_tokens.drop(session, user.id, "reset")
    email_tokens.drop(session, user.id, "verify")
    session.add(user)
    session.commit()
    session.refresh(user)
    login_guard.clear(user.email)
    login_guard.clear(user.username)
    logger.info("password_reset", user_id=user.id)
    return _signed_in(user)


@auth_router.post('/email/verify')
@limiter.limit("20/minute")
def verify_email(request: Request, body: LinkToken, session: Session = Depends(get_session)):
    """The link from the verification letter; it works without signing in (the letter may be
    opened on a phone)."""
    user = email_tokens.consume(session, body.token, "verify")
    if user is None:
        session.commit()
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=BAD_LINK)
    if user.email_verified_at is None:
        user.email_verified_at = datetime.now(timezone.utc)
        session.add(user)
    session.commit()
    logger.info("email_verified", user_id=user.id)
    return {"email_verified": True}


@auth_router.post('/email/resend')
@limiter.limit("5/hour", key_func=get_user_email)
def resend_verification(request: Request, body: ResendRequest, background: BackgroundTasks,
                        current_user: User = Depends(get_current_user),
                        session: Session = Depends(get_session)):
    if current_user.email_verified_at is not None:
        return {"email_verified": True, "sent": False}
    if not mailer.enabled():
        _no_mail()
    if not _first_in(f"mailcool:verify:{current_user.id}", 60):
        raise HTTPException(status_code=status.HTTP_429_TOO_MANY_REQUESTS,
                            detail="Лист щойно надіслано — зачекайте хвилину")
    token = email_tokens.issue(session, current_user, "verify")
    background.add_task(mailer.send, current_user.email, "verify", _letter_lang(current_user, body.lang), token)
    logger.info("verification_resent", user_id=current_user.id)
    return {"email_verified": False, "sent": True}
