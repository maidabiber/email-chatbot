"""Build a bounded, local search context from previously cited messages."""

from dataclasses import dataclass

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.models import EmailAccount, EmailMessage, Message, MessageRole
from app.services.conversation_service import get_conversation

MAX_TURNS = 3


@dataclass(frozen=True)
class SearchContext:
    question: str
    email_ids: tuple[int, ...]


def recent_context(
    db: Session, *, user_id: int, conversation_id: int, account_id: int | None = None
) -> list[SearchContext]:
    """Return recent questions and accessible source IDs, oldest first."""
    get_conversation(db, user_id=user_id, conversation_id=conversation_id)
    # Each completed turn is saved atomically as a question and a reply.
    rows = db.execute(
        select(Message.role, Message.content, Message.sources)
        .where(Message.conversation_id == conversation_id)
        .order_by(Message.id.desc())
        .limit(2 * MAX_TURNS)
    ).all()
    turns = []
    for reply, question in zip(rows[::2], rows[1::2]):
        if reply.role != MessageRole.ASSISTANT or question.role != MessageRole.USER:
            continue
        ids = tuple(dict.fromkeys(
            source["email_id"] for source in reply.sources
            if isinstance(source, dict) and type(source.get("email_id")) is int
        ))
        if ids:
            turns.append(SearchContext(question.content, ids))
    if not turns:
        return []

    # A stored reference is not proof that the account is still accessible.
    query = (
        select(EmailMessage.id)
        .join(EmailMessage.account)
        .where(
            EmailAccount.user_id == user_id,
            EmailMessage.id.in_({mid for turn in turns for mid in turn.email_ids}),
        )
    )
    if account_id is not None:
        query = query.where(EmailAccount.id == account_id)
    allowed = set(db.scalars(query))
    # Drop mixed-account turns in full to avoid carrying over unrelated details.
    return [turn for turn in reversed(turns) if allowed.issuperset(turn.email_ids)]
