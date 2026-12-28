from fastapi import HTTPException
from sqlalchemy import select, update
from sqlalchemy.orm import Session, undefer

from app.models import EmailAccount, EmailAttachment, EmailMessage
from app.schemas.gmail import IndexSyncResult
from app.services.attachment_storage import save_file
from app.services.attachments import files_from_payload, read_attachment
from app.services.email_body import message_payload, read_message_body
from app.services.email_storage import get_saved_message, save_message_body, save_messages
from app.services.gmail_access import authorize_gmail, select_account
from app.services.gmail_messages import read_inbox
from app.services.google_oauth_service import google_session
from app.services.pdf_text import extract_pdf_pages
from app.services.vector_storage import store_vectors


def index_pdfs(db: Session, http, user_id: int, message: EmailMessage,
               source: tuple[str, dict] | None, result: IndexSyncResult) -> None:
    # Gmail message parts are immutable. Retry failed imports without downloading saved PDFs.
    cached = set(db.scalars(select(EmailAttachment.part_id).where(
        EmailAttachment.email_id == message.id, EmailAttachment.pages.is_not(None)
    )))
    db.close()
    failures = result.pdfs_failed
    if source is not None and not message.pdfs_scanned:
        url, payload = source
        for info, body in files_from_payload(payload):
            if info.part_id in cached:
                continue
            if info.mime_type.lower() != "application/pdf" and not info.filename.lower().endswith(".pdf"):
                continue
            try:
                content = read_attachment(http, url, info, body)
                pages = extract_pdf_pages(content)
                save_file(db, user_id, message, info, content, pages)
                cached.add(info.part_id)
            except HTTPException as exc:
                if exc.status_code not in (404, 409, 413, 415, 422, 502, 504):
                    raise
                result.pdfs_failed += 1
        if result.pdfs_failed == failures:
            with db.begin():
                db.execute(update(EmailMessage).where(
                    EmailMessage.id == message.id,
                    EmailMessage.account.has(EmailAccount.user_id == user_id),
                ).values(pdfs_scanned=True))

    for part_id in sorted(cached):
        try:
            if store_vectors(db, message, user_id, part_id):
                result.pdfs_ready += 1
            else:
                result.pdfs_empty += 1
        except HTTPException as exc:
            if exc.status_code not in (404, 409, 415, 422):
                raise
            result.pdfs_failed += 1
        finally:
            db.close()


def sync_and_index(db: Session, user_id: int, account_id: int | None, pages: int = 1) -> IndexSyncResult:
    account = select_account(db, user_id, account_id)
    selected_id = account.id
    token = account.encrypted_refresh_token
    db.close()

    with google_session() as http:
        authorize_gmail(http, token)
        previews = read_inbox(http, pages)
        saved = save_messages(db, selected_id, previews)
        result = IndexSyncResult(
            fetched=len(previews), saved=saved, skipped=len(previews) - saved
        )
        for preview in previews:
            message = db.scalar(
                select(EmailMessage).join(EmailMessage.account)
                .options(undefer(EmailMessage.body))
                .where(
                    EmailAccount.user_id == user_id,
                    EmailMessage.email_account_id == selected_id,
                    EmailMessage.gmail_message_id == preview.id,
                )
            )
            if message is None:
                raise HTTPException(404, "Email not found.")
            email_id = message.id
            try:
                db.close()
                needs_payload = message.body is None or not message.pdfs_scanned
                source = message_payload(http, preview.id) if needs_payload else None
                if message.body is None:
                    body = read_message_body(http, preview.id, source=source)
                    if not save_message_body(
                        db, user_id=user_id, email_id=email_id,
                        account_id=selected_id, gmail_id=preview.id, body=body,
                    ):
                        raise HTTPException(404, "Email not found.")
                    result.bodies_saved += 1
                    message = get_saved_message(db, user_id=user_id, email_id=email_id)
                    if message is None:
                        raise HTTPException(404, "Email not found.")

                count = store_vectors(db, message, user_id, None)
                if count:
                    result.ready += 1
                else:
                    result.empty += 1
                db.close()
                index_pdfs(db, http, user_id, message, source, result)
            except HTTPException as exc:
                # Stop on account-wide failures and rate limits. Completed work persists.
                if exc.status_code not in (404, 409, 422, 502, 504):
                    raise
                result.failed_email_ids.append(email_id)
            finally:
                db.close()
        return result
