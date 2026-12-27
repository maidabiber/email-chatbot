from datetime import datetime, timezone
from email.header import decode_header, make_header
from urllib.parse import quote

import requests
from fastapi import HTTPException

from app.schemas.gmail import GmailMessage
from app.services.gmail_access import authorize_gmail
from app.services.google_oauth_service import google_session

MESSAGES_URL = "https://gmail.googleapis.com/gmail/v1/users/me/messages"
INBOX_LIMIT = 10


def fetch_json(http: requests.Session, url: str, params: dict) -> dict:
    try:
        response = http.get(url, params=params, timeout=10, allow_redirects=False)
        if response.status_code == 429:
            raise HTTPException(429, "Gmail rate limit reached. Try again later.")
        if response.status_code in (401, 403):
            raise HTTPException(403, "Gmail access denied. Check your permissions.")
        if response.status_code == 404 and url != MESSAGES_URL:
            return {}  # A message may disappear between listing and retrieval.
        response.raise_for_status()
        return response.json()
    except requests.Timeout:
        raise HTTPException(504, "Gmail timed out.") from None
    except (requests.RequestException, ValueError):
        raise HTTPException(502, "Could not retrieve Gmail messages.") from None


def header_text(value: str) -> str:
    try:
        return str(make_header(decode_header(value)))
    except (LookupError, UnicodeError, ValueError):
        return value


def parse_message(data: dict) -> GmailMessage:
    headers = {
        h["name"].lower(): header_text(h.get("value", ""))
        for h in data.get("payload", {}).get("headers", [])
        if h["name"].lower() in {"subject", "from"}
    }
    return GmailMessage(
        id=data["id"],
        subject=headers.get("subject", ""),
        sender=headers.get("from", ""),
        date=datetime.fromtimestamp(int(data["internalDate"]) / 1000, tz=timezone.utc),
        snippet=data.get("snippet", ""),
    )


def list_inbox(encrypted_token: bytes) -> list[GmailMessage]:
    with google_session() as http:
        authorize_gmail(http, encrypted_token)
        return read_inbox(http)


def inbox_ids(http: requests.Session, pages: int):
    params = {
        "labelIds": "INBOX", "maxResults": INBOX_LIMIT,
        "fields": "messages(id),nextPageToken",
    }
    seen_ids = set()
    tokens = set()
    for _ in range(pages):
        page = fetch_json(http, MESSAGES_URL, params.copy())
        for item in page.get("messages", [])[:INBOX_LIMIT]:
            if item["id"] not in seen_ids:
                seen_ids.add(item["id"])
                yield item["id"]
        token = page.get("nextPageToken")
        if not token or token in tokens:
            break
        tokens.add(token)
        params["pageToken"] = token


def read_inbox(http: requests.Session, pages: int = 1) -> list[GmailMessage]:
    messages = []
    try:
        for message_id in inbox_ids(http, pages):
            url = f"{MESSAGES_URL}/{quote(message_id, safe='')}"
            data = fetch_json(http, url, {
                "format": "metadata",
                "metadataHeaders": ["Subject", "From"],
                "fields": "id,internalDate,snippet,payload(headers)",
            })
            if data:
                messages.append(parse_message(data))
    except (KeyError, TypeError, ValueError, OverflowError, OSError, AttributeError):
        raise HTTPException(502, "Invalid message data from Gmail.") from None
    return sorted(messages, key=lambda message: message.date, reverse=True)
