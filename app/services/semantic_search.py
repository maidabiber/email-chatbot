import re

from sqlalchemy import and_, case, func, select
from sqlalchemy.orm import Session

from app.models import ChunkVector, EmailAccount, EmailAttachment, EmailMessage
from app.schemas.search import SearchHit, SearchRequest
from app.services.embeddings import MODEL_ID, embed
from app.services.job_alerts import hiring_company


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
    # A subject keyword can break a close semantic match without changing the
    # raw similarity score used by chat for its confidence cutoff.
    terms = list(dict.fromkeys(re.findall(r"\w{4,}", request.question.lower())))
    terms = [t for t in terms if t not in {"what", "which", "when", "where", "from", "about"}]
    rank = distance
    if terms:
        pattern = r"\m(" + "|".join(terms[:8]) + r")\M"
        rank = distance - case((EmailMessage.subject.regexp_match(pattern, flags="i"), 0.03), else_=0.0)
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
    company = hiring_company(request.question)
    if company:
        statement = statement.where(
            ChunkVector.source_key == "",
            EmailMessage.subject.istartswith(company + " is hiring ", autoescape=True),
        )
    if request.account_id is not None:
        statement = statement.where(EmailAccount.id == request.account_id)
    return [SearchHit(**row) for row in db.execute(statement).mappings() if row["text"]]
