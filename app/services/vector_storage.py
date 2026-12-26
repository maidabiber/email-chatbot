from fastapi import HTTPException
from sqlalchemy import delete, select
from sqlalchemy.orm import Session

from app.models import ChunkVector, EmailAccount, EmailMessage
from app.schemas.email_message import TextChunk
from app.services.attachment_storage import saved_file
from app.services.embeddings import MODEL_ID, embed
from app.services.text_chunking import chunk_text


def local_chunks(db: Session, message: EmailMessage, part_id: str | None):
    if part_id is None:
        if message.body is None:
            raise HTTPException(404, "Email body has not been saved.")
        return chunk_text(message.body, message.id)

    item = saved_file(db, message.id, part_id, text=True)
    if item.pages is None:
        raise HTTPException(415, "Only PDF attachments are supported.")
    return (
        chunk
        for page in item.pages
        for chunk in chunk_text(
            page["text"], message.id, part_id=part_id, page=page["page"]
        )
    )


def saved_vectors(db: Session, email_id: int, part_id: str | None, offset=0, limit=None):
    statement = select(ChunkVector).where(
        ChunkVector.email_id == email_id,
        ChunkVector.source_key == (part_id or ""),
        ChunkVector.model == MODEL_ID,
        ChunkVector.chunk_index >= offset,
    ).order_by(ChunkVector.chunk_index).limit(limit)
    return db.scalars(statement).all()


def matches(row: ChunkVector, chunk: TextChunk) -> bool:
    return (row.page, row.start_offset, row.end_offset) == (chunk.page, chunk.start, chunk.end)


def store_vectors(db: Session, message: EmailMessage, user_id: int, part_id: str | None) -> int:
    email_id = message.id
    chunks = list(local_chunks(db, message, part_id))
    existing = saved_vectors(db, email_id, part_id)
    if len(existing) == len(chunks) and all(matches(r, c) for r, c in zip(existing, chunks)):
        return len(chunks)

    # Release the connection during CPU work. No partial results if inference fails.
    db.close()
    rows = [
        ChunkVector(
            email_id=email_id, source_key=part_id or "", chunk_index=index,
            model=MODEL_ID, page=chunk.page, start_offset=chunk.start,
            end_offset=chunk.end, embedding=embed(chunk.text),
        )
        for index, chunk in enumerate(chunks)
    ]
    with db.begin():
        current = db.scalar(
            select(EmailMessage).join(EmailMessage.account).where(
                EmailMessage.id == email_id, EmailAccount.user_id == user_id
            ).with_for_update()
        )
        if current is None:
            raise HTTPException(404, "Email not found.")
        if list(local_chunks(db, current, part_id)) != chunks:
            raise HTTPException(409, "Source changed. Retry indexing.")
        db.execute(delete(ChunkVector).where(
            ChunkVector.email_id == email_id, ChunkVector.source_key == (part_id or "")
        ))
        db.add_all(rows)
    return len(rows)
