import json
import os

from cryptography.fernet import Fernet, InvalidToken
from fastapi import HTTPException
from google.auth.exceptions import GoogleAuthError, RefreshError
from google.auth.transport.requests import Request
from google.oauth2.credentials import Credentials
from requests import Session as HTTPSession
from sqlalchemy import func, select
from sqlalchemy.orm import Session, undefer

from app.models import EmailAccount
from app.services.google_oauth_service import CREDENTIALS_PATH, GMAIL_SCOPE


def select_account(db: Session, user_id: int, account_id: int | None) -> EmailAccount:
    query = select(EmailAccount).options(
        undefer(EmailAccount.encrypted_refresh_token)
    ).where(
        EmailAccount.user_id == user_id,
        func.lower(EmailAccount.provider) == "gmail",
        EmailAccount.encrypted_refresh_token.is_not(None),
    )
    if account_id is not None:
        query = query.where(EmailAccount.id == account_id)
    accounts = db.scalars(query.limit(2)).all()
    if not accounts:
        raise HTTPException(404, "Connected Gmail account not found.")
    if len(accounts) > 1:
        raise HTTPException(400, "Choose a Gmail account using account_id.")
    return accounts[0]


def authorize_gmail(http: HTTPSession, encrypted_token: bytes) -> None:
    try:
        config = json.loads(CREDENTIALS_PATH.read_text(encoding="utf-8"))["web"]
        cipher = Fernet(os.environ["GMAIL_TOKEN_KEY"])
        credentials = Credentials(
            token=None,
            refresh_token=cipher.decrypt(encrypted_token).decode(),
            token_uri="https://oauth2.googleapis.com/token",
            client_id=config["client_id"],
            client_secret=config["client_secret"],
            scopes=[GMAIL_SCOPE],
        )
    except (OSError, InvalidToken, KeyError, ValueError, TypeError):
        raise HTTPException(503, "Gmail credentials are unavailable.") from None

    try:
        credentials.refresh(Request(session=http))
    except RefreshError as exc:
        if any(isinstance(arg, dict) and arg.get("error") == "invalid_grant"
               for arg in exc.args):
            raise HTTPException(403, "Gmail authorization expired. Reconnect Gmail.") from None
        raise HTTPException(502, "Could not refresh Gmail access.") from None
    except GoogleAuthError:
        raise HTTPException(502, "Could not reach Google authorization.") from None
    credentials.apply(http.headers)
