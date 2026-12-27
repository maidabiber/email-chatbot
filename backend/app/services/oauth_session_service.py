import json
from secrets import token_urlsafe

from fastapi import Depends, HTTPException, Request
from redis import Redis
from redis.exceptions import RedisError
from sqlalchemy.orm import Session

from app.database import get_db
from app.models import User

SESSION_TTL = 600
LOGIN_TTL = 3600
LOGIN_COOKIE = "app_session"
client = Redis(
    host="127.0.0.1",
    port=6380,
    decode_responses=True,
    socket_connect_timeout=2,
    socket_timeout=2,
)


def create_oauth_session(**data) -> str:
    session_id = token_urlsafe(32)
    client.set(f"oauth:session:{session_id}", json.dumps(data), ex=SESSION_TTL)
    return session_id


def consume_oauth_session(session_id: str) -> dict | None:
    data = client.getdel(f"oauth:session:{session_id}")
    return json.loads(data) if data is not None else None


def start_login(user_id: int) -> str:
    session_id = token_urlsafe(32)
    client.set(f"login:{session_id}", str(user_id), ex=LOGIN_TTL)
    return session_id


def signed_in_id(request: Request) -> int:
    session_id = request.cookies.get(LOGIN_COOKIE)
    try:
        value = client.get(f"login:{session_id}") if session_id else None
    except RedisError:
        raise HTTPException(503, "Session storage is unavailable.") from None
    if not value:
        raise HTTPException(401, "Sign in with Google first.")
    return int(value)


def current_user(request: Request, db: Session = Depends(get_db)) -> User:
    user = db.get(User, signed_in_id(request))
    if user is None or not user.google_sub or user.deleted_at is not None:
        raise HTTPException(401, "Sign in with Google first.")
    return user


def protect_google_profile(user_id: int, request: Request, db: Session = Depends(get_db)):
    user = db.get(User, user_id)
    if user and user.google_sub and signed_in_id(request) != user_id:
        raise HTTPException(403, "Access denied.")
