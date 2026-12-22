from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.orm import Session

from app.models import EmailMessage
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
