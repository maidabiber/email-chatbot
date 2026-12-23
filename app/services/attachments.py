from email.message import Message
from urllib.parse import quote

from fastapi import HTTPException

from app.schemas.email_message import AttachmentInfo
from app.services.gmail_access import authorize_gmail
from app.services.gmail_messages import MESSAGES_URL, fetch_json
from app.services.google_oauth_service import google_session


def attachment_parts(part: dict):
    """Walk the MIME tree, stopping at files and skipping inline resources."""
    headers = Message()
    for header in part.get("headers", []):
        headers[header["name"]] = header["value"]
    disposition = headers.get_content_disposition()
    filename = part.get("filename") or headers.get_filename()
    if disposition == "attachment" or filename:
        if disposition != "inline" and (disposition == "attachment" or not headers.get("Content-ID")):
            yield AttachmentInfo(
                part_id=part.get("partId") or "root",
                filename=filename or "attachment",
                mime_type=part["mimeType"],
                size_bytes=part["body"]["size"],
            ), part["body"]
        return

    for child in part.get("parts", []):
        yield from attachment_parts(child)


def message_files(http, url: str):
    data = fetch_json(http, url, {"format": "full", "fields": "payload"})
    if data == {}:
        raise HTTPException(404, "Email not found.")
    try:
        return list(attachment_parts(data["payload"]))
    except (LookupError, ValueError, TypeError, AttributeError, RecursionError):
        raise HTTPException(502, "Invalid attachment data from Gmail.") from None


def list_attachments(token: bytes, gmail_id: str) -> list[AttachmentInfo]:
    url = f"{MESSAGES_URL}/{quote(gmail_id, safe='')}"
    with google_session() as http:
        authorize_gmail(http, token)
        return [info for info, _ in message_files(http, url)]
