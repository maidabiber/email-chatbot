from datetime import datetime
from typing import TYPE_CHECKING

from sqlalchemy import DateTime, ForeignKey, Index, Text, UniqueConstraint, false
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.database import Base

if TYPE_CHECKING:
    from app.models.email_account import EmailAccount


class EmailMessage(Base):
    __tablename__ = "email_messages"
    __table_args__ = (
        UniqueConstraint(
            "email_account_id", "gmail_message_id",
            name="uq_email_messages_account_gmail_id",
        ),
        Index("ix_email_messages_account_received", "email_account_id", "received_at"),
    )

    id: Mapped[int] = mapped_column(primary_key=True)
    email_account_id: Mapped[int] = mapped_column(ForeignKey("email_accounts.id"))
    gmail_message_id: Mapped[str] = mapped_column(Text)
    subject: Mapped[str] = mapped_column(Text)
    sender: Mapped[str] = mapped_column(Text)
    received_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    snippet: Mapped[str] = mapped_column(Text)
    pdfs_scanned: Mapped[bool] = mapped_column(server_default=false())
    body: Mapped[str | None] = mapped_column(Text, deferred=True)

    account: Mapped["EmailAccount"] = relationship(back_populates="messages")
