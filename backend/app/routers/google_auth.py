from secrets import compare_digest, token_urlsafe

from fastapi import APIRouter, Depends, HTTPException, Request
from fastapi.responses import JSONResponse, RedirectResponse
from google.auth.exceptions import GoogleAuthError
from oauthlib.oauth2 import OAuth2Error
from redis.exceptions import RedisError
from requests.exceptions import RequestException
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.database import get_db
from app.models import User
from app.schemas.user import UserResponse
from app.services import google_oauth_service as google
from app.services import oauth_session_service as sessions

router = APIRouter(prefix="/auth/google", tags=["Google OAuth"])

COOKIE = "gmail_oauth_session"
CALLBACK_PATH = "/auth/google/callback"
HEADERS = {"Cache-Control": "no-store", "Referrer-Policy": "no-referrer"}
SECURE = google.REDIRECT_URI.startswith("https://")


def result(message: str, status_code: int) -> JSONResponse:
    response = JSONResponse({"detail": message}, status_code=status_code, headers=HEADERS)
    response.delete_cookie(COOKIE, path=CALLBACK_PATH)
    return response


def begin(request: Request, connect: bool):
    try:
        nonce = token_urlsafe(32)
        url, state, verifier = google.generate_authorization_url(connect, nonce)
        session_id = sessions.create_oauth_session(
            state=state, code_verifier=verifier, nonce=nonce, connect=connect,
            login_id=request.cookies.get(sessions.LOGIN_COOKIE) if connect else None,
        )
    except (OSError, ValueError, KeyError, RedisError):
        return result("Google authorization is unavailable.", 503)

    response = RedirectResponse(url, status_code=302, headers=HEADERS)
    response.set_cookie(
        COOKIE, session_id, max_age=sessions.SESSION_TTL, path=CALLBACK_PATH,
        httponly=True, secure=SECURE, samesite="lax",
    )
    return response


@router.get("/login", response_class=RedirectResponse, status_code=302)
def google_login(request: Request):
    return begin(request, connect=False)


@router.get("/connect", response_class=RedirectResponse, status_code=302,
            dependencies=[Depends(sessions.current_user)])
def gmail_connect(request: Request):
    return begin(request, connect=True)


@router.get("/me", response_model=UserResponse)
def me(user: User = Depends(sessions.current_user)):
    return user


@router.post("/logout")
def logout(request: Request):
    session_id = request.cookies.get(sessions.LOGIN_COOKIE)
    if session_id:
        try:
            sessions.client.delete(f"login:{session_id}")
        except RedisError:
            return result("Session storage is unavailable.", 503)
    response = result("Signed out.", 200)
    response.delete_cookie(sessions.LOGIN_COOKIE)
    return response


@router.get("/callback")
def google_callback(
    request: Request,
    state: str = "",
    code: str = "",
    error: str | None = None,
    db: Session = Depends(get_db),
):
    session_id = request.cookies.get(COOKIE)
    invalid = "Invalid or expired authorization session."
    if not session_id or not state or not state.isascii():
        return result(invalid, 400)

    try:
        session = sessions.consume_oauth_session(session_id)
        if not session or not compare_digest(session["state"], state):
            return result(invalid, 400)
        if error == "access_denied":
            return result("Google authorization was declined.", 403)
        if error is not None or not code:
            return result("Google authorization failed.", 400)

        previous = request.cookies.get(sessions.LOGIN_COOKIE)
        if session["connect"]:
            if not previous or session["login_id"] != previous:
                return result("Sign-in session changed. Reconnect Gmail.", 401)
            user = sessions.current_user(request, db)
            tokens = google.exchange_authorization_code(code, session)
            google.link_gmail(db, user, tokens)
            return result("Gmail connected.", 200)

        claims = google.exchange_authorization_code(code, session)
        user = google.sign_in(db, claims)
        if previous:
            sessions.client.delete(f"login:{previous}")
        login_id = sessions.start_login(user.id)
        response = result("Signed in with Google.", 200)
        response.set_cookie(
            sessions.LOGIN_COOKIE, login_id, max_age=sessions.LOGIN_TTL,
            httponly=True, secure=SECURE, samesite="lax",
        )
        return response
    except HTTPException as exc:
        return result(exc.detail, exc.status_code)
    except IntegrityError:
        db.rollback()
        return result("This account could not be linked.", 409)
    except RedisError:
        return result("Session storage is unavailable.", 503)
    except OAuth2Error:
        return result("Google rejected the authorization code.", 400)
    except (RequestException, GoogleAuthError, OSError, ValueError, KeyError, Warning):
        return result("Could not complete Google authorization.", 502)
