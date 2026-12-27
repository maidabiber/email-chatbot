from sqlalchemy import delete, or_, select, update
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.orm import Session

from app.models import ChunkVector, EmailAccount, EmailMessage
from app.schemas.gmail import GmailMessage


def save_messages(
    db: Session,
    account_id: int,
    messages: list[GmailMessage],
) -> int:
    """Save previews for an already authorized account and count new rows."""
    if not messages:
        return 0

    rows = [
        {
            "email_account_id": account_id,
            "gmail_message_id": message.id,
            "subject": message.subject,
            "sender": message.sender,
            "received_at": message.date,
            "snippet": message.snippet,
        }
        for message in messages
    ]

    statement = insert(EmailMessage).values(rows).on_conflict_do_nothing(
        index_elements=["email_account_id", "gmail_message_id"]
    )
    try:
        inserted_ids = db.scalars(statement.returning(EmailMessage.id)).all()
        db.commit()
    except Exception:
        db.rollback()
        raise

    return len(inserted_ids)


def list_saved_messages(
    db: Session,
    *,
    user_id: int,
    account_id: int | None,
    limit: int,
    offset: int,
    search: str | None = None,
) -> list[EmailMessage]:
    statement = select(EmailMessage).join(EmailMessage.account).where(
        EmailAccount.user_id == user_id
    )
    if account_id is not None:
        statement = statement.where(EmailMessage.email_account_id == account_id)

    if search:
        statement = statement.where(
            or_(
                EmailMessage.subject.icontains(search, autoescape=True),
                EmailMessage.sender.icontains(search, autoescape=True),
                EmailMessage.snippet.icontains(search, autoescape=True),
            )
        )

    statement = statement.order_by(
        EmailMessage.received_at.desc(), EmailMessage.id.desc()
    ).limit(limit).offset(offset)
    return list(db.scalars(statement))


def get_saved_message(
    db: Session, *, user_id: int, email_id: int
) -> EmailMessage | None:
    statement = select(EmailMessage).join(EmailMessage.account).where(
        EmailMessage.id == email_id,
        EmailAccount.user_id == user_id,
    )
    return db.scalar(statement)


def save_message_body(
    db: Session, *, user_id: int, email_id: int, account_id: int, gmail_id: str, body: str
) -> bool:
    """Recheck ownership after the Gmail request before saving the text."""
    statement = (
        update(EmailMessage)
        .where(
            EmailMessage.id == email_id,
            EmailMessage.email_account_id == account_id,
            EmailMessage.gmail_message_id == gmail_id,
            EmailMessage.account.has(EmailAccount.user_id == user_id),
        )
        .values(body=body.replace("\x00", ""))
        .returning(EmailMessage.id)
    )
    try:
        saved_id = db.scalar(statement)
        if saved_id is not None:
            db.execute(delete(ChunkVector).where(
                ChunkVector.email_id == email_id, ChunkVector.source_key == ""
            ))
        db.commit()
    except Exception:
        db.rollback()
        raise
    return saved_id is not None
