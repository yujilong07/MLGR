import os

from slowapi import Limiter
from fastapi import Request
from jose import jwt, JWTError
from app.config import settings
from app.security import client_ip

# Counters live in Redis, so the limits hold across uvicorn workers and server instances
# (in memory every process would count on its own). While Redis is unreachable they are
# counted in memory instead of failing requests.
# RATE_LIMIT_STORAGE_URI=memory:// keeps them per process.
limiter = Limiter(
    key_func=client_ip,
    storage_uri=os.getenv("RATE_LIMIT_STORAGE_URI") or settings.redis_url,
    in_memory_fallback_enabled=True,
    key_prefix="rl",
)


def get_user_email(request: Request) -> str:
    try:
        # Authorization header (regular requests)
        auth = request.headers.get("Authorization", "")
        token = auth.removeprefix("Bearer ").strip()
        # query param fallback for EventSource / SSE (can't set headers)
        if not token:
            token = request.query_params.get("token", "")
        if not token:
            return client_ip(request)
        payload = jwt.decode(token, settings.secret_key, algorithms=["HS256"])
        email = payload.get("email")
        return email or client_ip(request)
    except (JWTError, Exception):
        return client_ip(request)


def everyone(request: Request) -> str:
    """One counter for the whole service: caps that hold however many addresses are used."""
    return "all"
