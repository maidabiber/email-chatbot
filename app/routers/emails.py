from itertools import islice
from typing import Literal
from urllib.parse import quote

from fastapi import APIRouter, Depends, HTTPException, Path, Query, Response
from sqlalchemy.orm import Session

from app.database import get_db
from app.models import EmailMessage, User
from app.schemas.email_message import (
    AttachmentInfo, EmbeddedChunk, EmailBodyResponse, EmailMessageResponse, PdfPage, TextChunk,
)
from app.schemas.search import SearchHit, SearchRequest
from app.services.attachment_storage import save_file, saved_file, saved_files
from app.services.attachments import download_attachment, list_attachments
from app.services.email_body import fetch_message_body
from app.services.email_storage import get_saved_message, list_saved_messages, save_message_body
from app.services.embeddings import MODEL_ID, embed
from app.services.gmail_access import select_account
from app.services.oauth_session_service import current_user
from app.services.pdf_text import extract_pdf_pages
from app.services.semantic_search import search_passages
from app.services.vector_storage import local_chunks, matches, saved_vectors, store_vectors

router = APIRouter(prefix="/emails", tags=["Emails"])


@router.get("", response_model=list[EmailMessageResponse])
def list_emails(
    response: Response,
    q: str | None = Query(None, max_length=200, pattern=r"\S"),
    account_id: int | None = Query(None, gt=0),
    limit: int = Query(10, ge=1, le=100),
    offset: int = Query(0, ge=0),
    user: User = Depends(current_user),
    db: Session = Depends(get_db),
):
    """Search saved previews from the signed-in user's accounts, newest first."""
    response.headers["Cache-Control"] = "private, no-store"
    return list_saved_messages(
        db,
        user_id=user.id,
        account_id=account_id,
        search=q.strip() if q else None,
        limit=limit,
        offset=offset,
    )


@router.post("/search", response_model=list[SearchHit])
def search_emails(
    request: SearchRequest,
    response: Response,
    user: User = Depends(current_user),
    db: Session = Depends(get_db),
):
    """Rank indexed email and PDF passages by similarity to a question."""
    response.headers["Cache-Control"] = "private, no-store"
    user_id = user.id
    db.close()  # Release the login query's connection during CPU inference.
    return search_passages(db, user_id, request)


def owned_message(
    email_id: int = Path(gt=0),
    user: User = Depends(current_user),
    db: Session = Depends(get_db),
) -> EmailMessage:
    message = get_saved_message(db, user_id=user.id, email_id=email_id)
    if message is None:
        raise HTTPException(status_code=404, detail="Email not found.")
    return message


@router.get("/{email_id}", response_model=EmailMessageResponse)
def get_email(response: Response, message: EmailMessage = Depends(owned_message)):
    """Read one saved preview by its local ID."""
    response.headers["Cache-Control"] = "private, no-store"
    return message


def read_from_gmail(db: Session, user_id: int, message: EmailMessage) -> str:
    account = select_account(db, user_id, message.email_account_id)
    token = account.encrypted_refresh_token
    gmail_id = message.gmail_message_id
    db.close()  # Release the database connection before calling Gmail.
    return fetch_message_body(token, gmail_id)


@router.get("/{email_id}/body", response_model=EmailBodyResponse)
def get_email_body(
    response: Response,
    source: Literal["gmail", "local"] = "gmail",
    message: EmailMessage = Depends(owned_message),
    user: User = Depends(current_user),
    db: Session = Depends(get_db),
):
    """Read live Gmail text or explicitly request the saved copy."""
    response.headers["Cache-Control"] = "private, no-store"
    if source == "local":
        body = message.body
        if body is None:
            raise HTTPException(404, "Email body has not been saved.")
    else:
        body = read_from_gmail(db, user.id, message)
    return EmailBodyResponse(id=message.id, body=body)


@router.post("/{email_id}/body", status_code=204)
def store_email_body(
    message: EmailMessage = Depends(owned_message),
    user: User = Depends(current_user),
    db: Session = Depends(get_db),
):
    """Fetch and save or refresh the text of one Gmail message."""
    user_id = user.id
    body = read_from_gmail(db, user_id, message)
    saved = save_message_body(
        db,
        user_id=user_id,
        email_id=message.id,
        account_id=message.email_account_id,
        gmail_id=message.gmail_message_id,
        body=body,
    )
    if not saved:
        raise HTTPException(404, "Email not found.")


def attachment_source(db: Session, user_id: int, message: EmailMessage) -> tuple[bytes, str]:
    account = select_account(db, user_id, message.email_account_id)
    source = (account.encrypted_refresh_token, message.gmail_message_id)
    db.close()
    return source


@router.post("/{email_id}/attachments/{part_id}", status_code=204)
def store_attachment(
    part_id: str,
    message: EmailMessage = Depends(owned_message),
    user: User = Depends(current_user),
    db: Session = Depends(get_db),
):
    """Save or replace a local file, extracting PDF pages before saving."""
    user_id = user.id
    source = attachment_source(db, user_id, message)
    info, content = download_attachment(*source, part_id)
    is_pdf = content.startswith(b"%PDF-") or info.mime_type.lower() == "application/pdf"
    pages = extract_pdf_pages(content) if is_pdf else None
    save_file(db, user_id, message, info, content, pages)


@router.get("/{email_id}/attachments", response_model=list[AttachmentInfo])
def get_attachments(
    response: Response,
    source: Literal["gmail", "local"] = "gmail",
    message: EmailMessage = Depends(owned_message),
    user: User = Depends(current_user),
    db: Session = Depends(get_db),
):
    """List Gmail attachments or locally saved copies."""
    response.headers["Cache-Control"] = "private, no-store"
    if source == "local":
        return saved_files(db, message.id)
    return list_attachments(*attachment_source(db, user.id, message))


@router.get("/{email_id}/attachments/{part_id}/download", response_class=Response)
def get_attachment_file(
    part_id: str,
    source: Literal["gmail", "local"] = "gmail",
    message: EmailMessage = Depends(owned_message),
    user: User = Depends(current_user),
    db: Session = Depends(get_db),
):
    """Download one file from Gmail or local storage."""
    if source == "local":
        info = saved_file(db, message.id, part_id)
        content = info.content
    else:
        info, content = download_attachment(*attachment_source(db, user.id, message), part_id)
    name = info.filename.replace("\\", "/").split("/")[-1]
    name = "".join(c for c in name if c.isprintable()).strip(" .") or "attachment"
    return Response(content, media_type="application/octet-stream", headers={
        "Cache-Control": "private, no-store",
        "Content-Disposition": f"attachment; filename*=UTF-8''{quote(name, safe='')}",
        "X-Content-Type-Options": "nosniff",
    })


@router.get("/{email_id}/attachments/{part_id}/text", response_model=list[PdfPage])
def get_attachment_text(
    response: Response,
    part_id: str,
    source: Literal["gmail", "local"] = "gmail",
    message: EmailMessage = Depends(owned_message),
    user: User = Depends(current_user),
    db: Session = Depends(get_db),
):
    """Read extracted PDF pages from Gmail or local storage."""
    response.headers["Cache-Control"] = "private, no-store"
    if source == "local":
        item = saved_file(db, message.id, part_id, text=True)
        if item.pages is None:
            raise HTTPException(415, "Only PDF attachments are supported.")
        return item.pages
    _, content = download_attachment(*attachment_source(db, user.id, message), part_id)
    return extract_pdf_pages(content)


@router.get("/{email_id}/chunks", response_model=list[TextChunk])
def preview_chunks(
    response: Response,
    part_id: str | None = Query(None, min_length=1),
    message: EmailMessage = Depends(owned_message),
    db: Session = Depends(get_db),
):
    """Preview local email chunks or pass a part ID for a saved PDF."""
    response.headers["Cache-Control"] = "private, no-store"
    return list(local_chunks(db, message, part_id))


@router.get("/{email_id}/embeddings", response_model=list[EmbeddedChunk])
def preview_embeddings(
    response: Response,
    source: Literal["preview", "local"] = "preview",
    part_id: str | None = Query(None, min_length=1),
    offset: int = Query(0, ge=0),
    limit: int = Query(1, ge=1, le=8),
    message: EmailMessage = Depends(owned_message),
    db: Session = Depends(get_db),
):
    """Preview chunk vectors or read them from PostgreSQL with source=local."""
    response.headers["Cache-Control"] = "private, no-store"
    chunks = list(islice(local_chunks(db, message, part_id), offset, offset + limit))
    if source == "local":
        rows = saved_vectors(db, message.id, part_id, offset, limit)
        if len(rows) != len(chunks) or any(
            not matches(row, chunk) for row, chunk in zip(rows, chunks)
        ):
            raise HTTPException(404, "Embeddings not saved. Index this source first.")
        return [
            EmbeddedChunk(**chunk.model_dump(), model=row.model, embedding=list(row.embedding))
            for row, chunk in zip(rows, chunks)
        ]
    db.close()
    return [
        EmbeddedChunk(**chunk.model_dump(), model=MODEL_ID, embedding=embed(chunk.text))
        for chunk in chunks
    ]


@router.post("/{email_id}/embeddings")
def index_embeddings(
    response: Response,
    part_id: str | None = Query(None, min_length=1),
    message: EmailMessage = Depends(owned_message),
    user: User = Depends(current_user),
    db: Session = Depends(get_db),
):
    """Index one saved body or PDF using the local model."""
    response.headers["Cache-Control"] = "private, no-store"
    count = store_vectors(db, message, user.id, part_id)
    return {"email_id": message.id, "part_id": part_id, "model": MODEL_ID, "count": count}
