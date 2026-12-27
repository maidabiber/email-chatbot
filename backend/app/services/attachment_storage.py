from fastapi import HTTPException
from sqlalchemy import delete, select
from sqlalchemy.orm import Session, undefer

from app.models import ChunkVector, EmailAccount, EmailAttachment, EmailMessage
from app.schemas.email_message import AttachmentInfo, PdfPage


def saved_files(db: Session, email_id: int):
    query = select(EmailAttachment).where(EmailAttachment.email_id == email_id)
    return db.scalars(query.order_by(EmailAttachment.part_id)).all()


def saved_file(db: Session, email_id: int, part_id: str, *, text: bool = False):
    field = EmailAttachment.pages if text else EmailAttachment.content
    item = db.get(EmailAttachment, (email_id, part_id), options=[undefer(field)])
    if item is None:
        raise HTTPException(404, "Saved attachment not found.")
    return item


def save_file(
    db: Session, user_id: int, message: EmailMessage, info: AttachmentInfo,
    content: bytes, pages: list[PdfPage] | None,
) -> None:
    # The previous transaction ended before the Gmail call. Recheck ownership
    # and serialize updates to the same message while replacing its local copy.
    with db.begin():
        owned_id = db.scalar(
            select(EmailMessage.id).join(EmailMessage.account).where(
                EmailMessage.id == message.id,
                EmailMessage.email_account_id == message.email_account_id,
                EmailMessage.gmail_message_id == message.gmail_message_id,
                EmailAccount.user_id == user_id,
            ).with_for_update()
        )
        if owned_id is None:
            raise HTTPException(404, "Email not found.")
        db.execute(delete(ChunkVector).where(
            ChunkVector.email_id == owned_id, ChunkVector.source_key == info.part_id
        ))
        db.merge(EmailAttachment(
            email_id=owned_id,
            **info.model_dump(),
            content=content,
            pages=[page.model_dump() for page in pages] if pages is not None else None,
        ))
