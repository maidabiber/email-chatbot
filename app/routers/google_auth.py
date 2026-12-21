from secrets import compare_digest

from fastapi import APIRouter, Request
from fastapi.responses import JSONResponse, RedirectResponse
from oauthlib.oauth2 import OAuth2Error
from redis.exceptions import RedisError
from requests.exceptions import RequestException

from app.services.google_oauth_service import (
    REDIRECT_URI,
    exchange_authorization_code,
    generate_authorization_url,
)
from app.services.oauth_session_service import (
    SESSION_TTL,
    consume_oauth_session,
    create_oauth_session,
)

router = APIRouter(prefix="/auth/google", tags=["Google OAuth"])

COOKIE = "gmail_oauth_session"
CALLBACK_PATH = "/auth/google/callback"
HEADERS = {"Cache-Control": "no-store", "Referrer-Policy": "no-referrer"}


def result(message: str, status_code: int) -> JSONResponse:
    response = JSONResponse({"detail": message}, status_code=status_code, headers=HEADERS)
    response.delete_cookie(COOKIE, path=CALLBACK_PATH)
    return response


@router.get("/login", response_class=RedirectResponse, status_code=302)
def google_login():
    try:
        url, state, verifier = generate_authorization_url()
        session_id = create_oauth_session(state, verifier)
    except (OSError, ValueError, KeyError, RedisError):
        return result("Google authorization is unavailable.", 503)

    response = RedirectResponse(url, status_code=302, headers=HEADERS)
    response.set_cookie(
        COOKIE,
        session_id,
        max_age=SESSION_TTL,
        path=CALLBACK_PATH,
        httponly=True,
        secure=REDIRECT_URI.startswith("https://"),
        samesite="lax",
    )
    return response


@router.get("/callback")
def google_callback(
    request: Request,
    state: str = "",
    code: str = "",
    error: str | None = None,
):
    session_id = request.cookies.get(COOKIE)
    invalid = "Invalid or expired authorization session."
    if not session_id or not state or not state.isascii():
        return result(invalid, 400)

    try:
        session = consume_oauth_session(session_id)
    except RedisError:
        return result("Authorization session storage is unavailable.", 503)

    if not session or not compare_digest(session["state"], state):
        return result(invalid, 400)
    if error == "access_denied":
        return result("Google authorization was declined.", 403)
    if error is not None or not code:
        return result("Google authorization failed.", 400)

    try:
        exchange_authorization_code(code, session["code_verifier"])
    except OAuth2Error:
        return result("Google rejected the authorization code.", 400)
    except (RequestException, OSError, ValueError, KeyError, Warning):
        return result("Could not complete Google authorization.", 502)

    return result("Google authorization succeeded. Tokens were not saved.", 200)
