"""Failed logins counted per account (in Redis), not only per address: a password guesser
spreading attempts over many addresses still gets stopped. Counting only failures keeps a
user who types the right password unaffected; the window is short, so an attacker cannot
lock someone out for long."""
import os

from app.services import cache_service

MAX_FAILURES = int(os.getenv("LOGIN_MAX_FAILURES", "10"))
WINDOW_SECONDS = int(os.getenv("LOGIN_LOCK_MINUTES", "15")) * 60


def _key(credential: str) -> str:
    return f"loginfail:{credential.strip().lower()}"


def is_locked(credential: str) -> bool:
    try:
        return int(cache_service.r.get(_key(credential)) or 0) >= MAX_FAILURES
    except Exception:  # Redis down: logging in must still work
        return False


def record_failure(credential: str):
    try:
        r = cache_service.r
        # The window starts with the first failure; INCR keeps that expiry
        r.set(_key(credential), 0, ex=WINDOW_SECONDS, nx=True)
        r.incr(_key(credential))
    except Exception:
        pass


def clear(credential: str):
    try:
        cache_service.r.delete(_key(credential))
    except Exception:
        pass
