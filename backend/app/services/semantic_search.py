import re

from sqlalchemy import and_, case, func, select
from sqlalchemy.orm import Session

from app.models import ChunkVector, EmailAccount, EmailAttachment, EmailMessage
from app.schemas.search import SearchHit, SearchRequest
from app.services.embeddings import MODEL_ID, embed


def search_passages(
    db: Session, user_id: int, request: SearchRequest, *,
    email_ids: tuple[int, ...] | None = None,
    context: str = "",
) -> list[SearchHit]:
    """Rank only the current user's indexed passages and return their sources."""
    # Keep lexical ranking focused on the new question. Context is embedded locally.
    query = embed(f"{context}\n{request.question}" if context else request.question, query=True)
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
    # Rerank before LIMIT. Each distinct word contributes at most once, so
    # repeated boilerplate cannot inflate the score. Preserve raw cosine below.
    words = dict.fromkeys(re.findall(r"\w+", request.question.lower()))
    terms = [w for w in words if (len(w) >= 4 or any(c.isdigit() for c in w))
             and w not in {"what", "which", "when", "where", "from", "about"}]
    rank = distance
    for term in terms[:8]:
        pattern = rf"\m{term}\M"
        rank = rank - case(
            (EmailMessage.subject.regexp_match(pattern, flags="i"), 0.04),
            (snippet.regexp_match(pattern, flags="i"), 0.03),
            else_=0.0,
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
        .order_by(rank, ChunkVector.email_id, ChunkVector.source_key, ChunkVector.chunk_index)
        .limit(request.limit)
    )
    if email_ids is not None:
        statement = statement.where(ChunkVector.email_id.in_(email_ids))
    if request.account_id is not None:
        statement = statement.where(EmailAccount.id == request.account_id)
    return [SearchHit(**row) for row in db.execute(statement).mappings() if row["text"]]
