from sqlalchemy import and_, case, func, select
from sqlalchemy.orm import Session

from app.models import ChunkVector, EmailAccount, EmailAttachment, EmailMessage
from app.schemas.search import SearchHit, SearchRequest
from app.services.embeddings import MODEL_ID, embed


def search_passages(db: Session, user_id: int, request: SearchRequest) -> list[SearchHit]:
    """Rank only the current user's indexed passages and return their sources."""
    query = embed(request.question, query=True)
    distance = ChunkVector.embedding.cosine_distance(query)
    # PDF page numbers start at one. The saved JSON array starts at zero.
    source = case(
        (ChunkVector.source_key == "", EmailMessage.body),
        else_=EmailAttachment.pages[ChunkVector.page - 1]["text"].as_string(),
    )
    snippet = func.substr(
        source, ChunkVector.start_offset + 1,
        ChunkVector.end_offset - ChunkVector.start_offset,
    )
    statement = (
        select(
            ChunkVector.email_id, EmailMessage.subject, EmailAttachment.filename,
            func.nullif(ChunkVector.source_key, "").label("part_id"),
            ChunkVector.page, ChunkVector.start_offset.label("start"),
            ChunkVector.end_offset.label("end"), snippet.label("text"),
            (1 - distance).label("score"),
        )
        .select_from(ChunkVector)
        .join(EmailMessage, EmailMessage.id == ChunkVector.email_id)
        .join(EmailMessage.account)
        .outerjoin(EmailAttachment, and_(
            EmailAttachment.email_id == ChunkVector.email_id,
            EmailAttachment.part_id == ChunkVector.source_key,
        ))
        .where(EmailAccount.user_id == user_id, ChunkVector.model == MODEL_ID)
        .order_by(distance, ChunkVector.email_id, ChunkVector.source_key, ChunkVector.chunk_index)
        .limit(request.limit)
    )
    if request.account_id is not None:
        statement = statement.where(EmailAccount.id == request.account_id)
    return [SearchHit(**row) for row in db.execute(statement).mappings() if row["text"]]
