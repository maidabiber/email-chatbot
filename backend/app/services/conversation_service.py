from datetime import datetime, timezone

from fastapi import HTTPException
from sqlalchemy import select, update
from sqlalchemy.orm import Session

from app.models import Conversation, Message, MessageRole, User
from app.schemas.chat import ChatResponse


def list_conversations(
    db: Session, *, user_id: int, limit: int, offset: int
) -> list[Conversation]:
    statement = (
        select(Conversation)
        .where(Conversation.user_id == user_id, Conversation.deleted_at.is_(None))
        .order_by(Conversation.updated_at.desc(), Conversation.id.desc())
        .limit(limit)
        .offset(offset)
    )
    return list(db.scalars(statement))


def get_conversation(
    db: Session, *, user_id: int, conversation_id: int, for_update: bool = False
) -> Conversation:
    """Return only a conversation owned by the signed-in user."""
    statement = select(Conversation).join(Conversation.user).where(
        Conversation.id == conversation_id,
        Conversation.user_id == user_id,
        Conversation.deleted_at.is_(None),
        User.deleted_at.is_(None),
    )
    if for_update:
        statement = statement.with_for_update(of=Conversation)
    conversation = db.scalar(statement)
    if conversation is None:
        raise HTTPException(404, "Conversation not found.")
    return conversation


def rename_conversation(
    db: Session, *, user_id: int, conversation_id: int, title: str
) -> Conversation:
    """Rename an owned conversation without changing its last message time."""
    statement = (
        update(Conversation)
        .where(
            Conversation.id == conversation_id,
            Conversation.user_id == user_id,
            Conversation.deleted_at.is_(None),
        )
        .values(title=title, updated_at=Conversation.updated_at)
        .returning(Conversation)
    )
    try:
        conversation = db.scalar(statement)
        if conversation is None:
            raise HTTPException(404, "Conversation not found.")
        db.commit()
        return conversation
    except Exception:
        db.rollback()
        raise


def delete_conversation(db: Session, *, user_id: int, conversation_id: int) -> None:
    """Hide the conversation without deleting messages or citations."""
    try:
        conversation = get_conversation(
            db, user_id=user_id, conversation_id=conversation_id, for_update=True
        )
        conversation.deleted_at = datetime.now(timezone.utc)
        db.commit()
    except Exception:
        db.rollback()
        raise


def save_turn(
    db: Session,
    *,
    user_id: int,
    question: str,
    response: ChatResponse,
    conversation_id: int | None = None,
) -> int:
    """Save one completed question and answer together and return the conversation ID."""
    try:
        if conversation_id is None:
            active_user = db.scalar(select(User.id).where(
                User.id == user_id, User.deleted_at.is_(None)
            ))
            if active_user is None:
                raise HTTPException(404, "User not found.")
            title = " ".join(question.split())[:200].rstrip()
            conversation = Conversation(user_id=user_id, title=title)
            db.add(conversation)
            db.flush()
        else:
            # Serialize concurrent replies without locking during model inference.
            conversation = get_conversation(
                db, user_id=user_id, conversation_id=conversation_id, for_update=True
            )
            conversation.updated_at = datetime.now(timezone.utc)

        saved_id = conversation.id
        db.add_all([
            Message(conversation_id=saved_id, role=MessageRole.USER, content=question),
            Message(
                conversation_id=saved_id,
                role=MessageRole.ASSISTANT,
                content=response.answer,
                sources=[source.model_dump(mode="json") for source in response.sources],
            ),
        ])
        db.commit()
        return saved_id
    except Exception:
        db.rollback()
        raise
