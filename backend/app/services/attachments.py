import base64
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
    return files_from_payload(data.get("payload"))


def files_from_payload(payload: dict):
    try:
        return list(attachment_parts(payload))
    except (LookupError, ValueError, TypeError, AttributeError, RecursionError):
        raise HTTPException(502, "Invalid attachment data from Gmail.") from None


def list_attachments(token: bytes, gmail_id: str) -> list[AttachmentInfo]:
    url = f"{MESSAGES_URL}/{quote(gmail_id, safe='')}"
    with google_session() as http:
        authorize_gmail(http, token)
        return [info for info, _ in message_files(http, url)]


MAX_ATTACHMENT_BYTES = 10 * 1024 * 1024


def download_attachment(token: bytes, gmail_id: str, part_id: str) -> tuple[AttachmentInfo, bytes]:
    """Resolve the part inside this message before requesting any file bytes."""
    url = f"{MESSAGES_URL}/{quote(gmail_id, safe='')}"
    with google_session() as http:
        authorize_gmail(http, token)
        files = message_files(http, url)
        for info, body in files:
            if info.part_id == part_id:
                break
        else:
            raise HTTPException(404, "Attachment not found.")

        return info, read_attachment(http, url, info, body)


def read_attachment(http, url: str, info: AttachmentInfo, body: dict) -> bytes:
    if info.size_bytes > MAX_ATTACHMENT_BYTES:
        raise HTTPException(413, "Attachment exceeds 10 MiB.")
    if body.get("attachmentId"):
        key = quote(body["attachmentId"], safe="")
        body = fetch_json(http, f"{url}/attachments/{key}", {"fields": "data"})
        if body == {} and info.size_bytes:
            raise HTTPException(404, "Attachment not found.")

    encoded = body.get("data", "" if not info.size_bytes else None)
    if not isinstance(encoded, str) or len(encoded) > 4 * ((info.size_bytes + 2) // 3):
        raise HTTPException(502, "Invalid attachment data from Gmail.")
    try:
        content = base64.b64decode(encoded + "=" * (-len(encoded) % 4), altchars=b"-_", validate=True)
    except ValueError:
        raise HTTPException(502, "Invalid attachment data from Gmail.") from None
    if len(content) != info.size_bytes:
        raise HTTPException(502, "Incomplete attachment from Gmail.")
    return content
