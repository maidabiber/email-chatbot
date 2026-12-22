import os
import ssl
from pathlib import Path

import requests
import truststore
from cryptography.fernet import Fernet
from fastapi import HTTPException
from google.auth.transport.requests import Request as GoogleRequest
from google.oauth2 import id_token
from google_auth_oauthlib.flow import Flow
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.models import EmailAccount, User

CREDENTIALS_PATH = Path(__file__).resolve().parents[2] / "credentials.json"
LOGIN_SCOPES = ["openid", "https://www.googleapis.com/auth/userinfo.email"]
GMAIL_SCOPE = "https://www.googleapis.com/auth/gmail.readonly"
REDIRECT_URI = "http://127.0.0.1:8000/auth/google/callback"


class GoogleHTTPSAdapter(requests.adapters.HTTPAdapter):
    """Use the operating system trust store for Google service requests."""

    def init_poolmanager(self, *args, **kwargs):
        kwargs["ssl_context"] = truststore.SSLContext(ssl.PROTOCOL_TLS_CLIENT)
        super().init_poolmanager(*args, **kwargs)


def google_session() -> requests.Session:
    session = requests.Session()
    session.mount("https://", GoogleHTTPSAdapter())
    return session


def make_flow(connect: bool, verifier: str | None = None) -> Flow:
    return Flow.from_client_secrets_file(
        str(CREDENTIALS_PATH),
        scopes=[GMAIL_SCOPE] if connect else LOGIN_SCOPES,
        redirect_uri=REDIRECT_URI,
        code_verifier=verifier,
        autogenerate_code_verifier=verifier is None,
    )


def generate_authorization_url(connect: bool, nonce: str) -> tuple[str, str, str]:
    flow = make_flow(connect)
    if connect:
        url, state = flow.authorization_url(access_type="offline", prompt="consent")
    else:
        url, state = flow.authorization_url(access_type="online", nonce=nonce)
    return url, state, flow.code_verifier


def exchange_authorization_code(code: str, session: dict) -> dict:
    flow = make_flow(session["connect"], session["code_verifier"])
    with flow.oauth2session as oauth:
        oauth.mount("https://", GoogleHTTPSAdapter())
        try:
            tokens = flow.fetch_token(code=code, timeout=10)
        except Warning as exc:
            # Google can return both names for the same email permission.
            scopes = set(getattr(exc, "new_scope", []))
            if session["connect"] or scopes not in (
                {"openid", "email"}, {*LOGIN_SCOPES, "email"}
            ):
                raise
            tokens = exc.token
    if session["connect"]:
        return tokens

    with google_session() as http:
        claims = id_token.verify_oauth2_token(
            tokens["id_token"], GoogleRequest(session=http),
            audience=flow.client_config["client_id"],
        )
    if (claims.get("email_verified") is not True or not claims.get("email")
            or not claims.get("sub") or claims.get("nonce") != session["nonce"]):
        raise HTTPException(403, "Could not verify Google identity.")
    return claims


def sign_in(db: Session, claims: dict) -> User:
    user = db.scalar(select(User).where(User.google_sub == claims["sub"]))
    if user is not None:
        if user.deleted_at is not None:
            raise HTTPException(403, "This profile is inactive.")
        return user

    email = claims["email"]
    if db.scalar(select(User.id).where(User.email == email)) is not None:
        raise HTTPException(409, "This email belongs to an existing profile.")
    user = User(email=email, google_sub=claims["sub"], name=email.split("@")[0][:100])
    db.add(user)
    db.commit()
    return user


def link_gmail(db: Session, user: User, tokens: dict) -> EmailAccount:
    if not tokens.get("refresh_token"):
        raise HTTPException(400, "Google did not issue a refresh token. Reconnect Gmail.")
    with google_session() as http:
        response = http.get(
            "https://gmail.googleapis.com/gmail/v1/users/me/profile",
            headers={"Authorization": f"Bearer {tokens['access_token']}"},
            timeout=10,
            allow_redirects=False,
        )
    response.raise_for_status()
    address = response.json()["emailAddress"]
    account = db.scalar(select(EmailAccount).where(EmailAccount.email_address == address))
    if account is None:
        account = EmailAccount(user_id=user.id, email_address=address, provider="gmail")
        db.add(account)
    elif account.user_id != user.id or account.provider.lower() != "gmail":
        raise HTTPException(409, "This address is already linked.")

    cipher = Fernet(os.environ["GMAIL_TOKEN_KEY"])
    account.encrypted_refresh_token = cipher.encrypt(tokens["refresh_token"].encode())
    db.commit()
    return account
