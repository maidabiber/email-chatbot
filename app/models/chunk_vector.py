from pgvector.sqlalchemy import Vector
from sqlalchemy import JSON, ForeignKey, Text
from sqlalchemy.orm import Mapped, mapped_column

from app.database import Base


class ChunkVector(Base):
    __tablename__ = "chunk_vectors"

    email_id: Mapped[int] = mapped_column(
        ForeignKey("email_messages.id", ondelete="CASCADE"), primary_key=True
    )
    # Gmail part IDs are nonempty. An empty key identifies the message body.
    source_key: Mapped[str] = mapped_column(Text, primary_key=True)
    chunk_index: Mapped[int] = mapped_column(primary_key=True)
    model: Mapped[str] = mapped_column(Text)
    page: Mapped[int | None]
    start_offset: Mapped[int]
    end_offset: Mapped[int]
    embedding: Mapped[list[float]] = mapped_column(Vector(384).with_variant(JSON(), "sqlite"))
