import base64
from email.message import Message
from html.parser import HTMLParser
from urllib.parse import quote

from fastapi import HTTPException
from requests import Session

from app.services.gmail_access import authorize_gmail
from app.services.gmail_messages import MESSAGES_URL, fetch_json
from app.services.google_oauth_service import google_session


class HTMLText(HTMLParser):
    """Extract readable text without loading remote images or rendering markup."""

    def __init__(self):
        super().__init__()
        self.chunks = []
        self.hidden = 0

    def handle_starttag(self, tag, attrs):
        if tag in {"head", "script", "style", "template"}:
            self.hidden += 1
        elif not self.hidden and tag in {"br", "div", "p", "li", "tr", "td", "hr"}:
            self.chunks.append("\n")

    def handle_endtag(self, tag):
        if tag in {"head", "script", "style", "template"} and self.hidden:
            self.hidden -= 1
        elif not self.hidden and tag in {"div", "p", "li", "tr", "h1", "h2", "h3"}:
            self.chunks.append("\n")

    def handle_data(self, data):
        if not self.hidden:
            self.chunks.append(data)

    def text(self) -> str:
        lines = "".join(self.chunks).splitlines()
        return "\n".join(line.strip() for line in lines if line.strip())


def read_part(part: dict, load_data) -> tuple[str, str]:
    """Return the selected MIME type and text, skipping file attachments."""
    mime = part["mimeType"].lower()
    headers = Message()
    for header in part.get("headers", []):
        headers[header["name"]] = header["value"]
    if (
        part.get("filename")
        or headers.get_content_disposition() == "attachment"
        or headers.get_filename()
    ):
        return "", ""

    if mime.startswith("multipart/"):
        texts = []
        for child in part.get("parts", []):
            kind, text = read_part(child, load_data)
            if not text:
                continue
            if mime == "multipart/alternative" and kind == "text/plain":
                return kind, text
            texts.append(text)
        if mime == "multipart/alternative":
            return "text/html", texts[-1] if texts else ""
        return mime, "\n".join(texts)

    if mime not in {"text/plain", "text/html"}:
        return "", ""
    body = part["body"]
    if body.get("size") == 0 and not body.get("data"):
        return "", ""
    encoded = load_data(body["attachmentId"]) if body.get("attachmentId") else body["data"]
    raw = base64.b64decode(encoded + "=" * (-len(encoded) % 4), altchars=b"-_", validate=True)
    text = raw.decode(headers.get_content_charset() or "utf-8", errors="replace")
    if mime == "text/html":
        parser = HTMLText()
        parser.feed(text)
        parser.close()
        text = parser.text()
    return mime, text.strip()


def fetch_message_body(encrypted_token: bytes, gmail_id: str) -> str:
    with google_session() as http:
        authorize_gmail(http, encrypted_token)
        return read_message_body(http, gmail_id)


def message_payload(http: Session, gmail_id: str) -> tuple[str, dict]:
    url = f"{MESSAGES_URL}/{quote(gmail_id, safe='')}"
    data = fetch_json(http, url, {"format": "full", "fields": "payload"})
    if data == {}:
        raise HTTPException(404, "Email not found.")

    if not isinstance(data.get("payload"), dict):
        raise HTTPException(502, "Invalid message body from Gmail.")
    return url, data["payload"]


def read_message_body(http: Session, gmail_id: str, *, source=None) -> str:
    url, payload = source or message_payload(http, gmail_id)

    def load_data(part_id: str) -> str:
        # Gmail can store a large text part separately from the message.
        part_url = f"{url}/attachments/{quote(part_id, safe='')}"
        return fetch_json(http, part_url, {"fields": "data"})["data"]

    try:
        return read_part(payload, load_data)[1]
    except (LookupError, ValueError, TypeError, AttributeError, RecursionError):
        raise HTTPException(502, "Invalid message body from Gmail.") from None
