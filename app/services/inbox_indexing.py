from fastapi import HTTPException
from sqlalchemy import select
from sqlalchemy.orm import Session, undefer

from app.models import EmailAccount, EmailMessage
from app.schemas.gmail import IndexSyncResult
from app.services.email_body import read_message_body
from app.services.email_storage import get_saved_message, save_message_body, save_messages
from app.services.gmail_access import authorize_gmail, select_account
from app.services.gmail_messages import read_inbox
from app.services.google_oauth_service import google_session
from app.services.vector_storage import store_vectors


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
                if message.body is None:
                    db.close()
                    body = read_message_body(http, preview.id)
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
            except HTTPException as exc:
                # Stop on account-wide failures and rate limits. Completed work persists.
                if exc.status_code not in (404, 409, 422, 502, 504):
                    raise
                result.failed_email_ids.append(email_id)
            finally:
                db.close()
        return result
