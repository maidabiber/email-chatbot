from datetime import datetime
from typing import TYPE_CHECKING
from uuid import UUID

from sqlalchemy import DateTime, ForeignKey, String, func
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.database import Base

if TYPE_CHECKING:
    from app.models.email_message import EmailMessage
    from app.models.user import User


class EmailAccount(Base):
    __tablename__ = "email_accounts"

    id: Mapped[int] = mapped_column(primary_key=True)

    user_id: Mapped[int] = mapped_column(
        ForeignKey("users.id"),
        nullable=False
    )

    email_address: Mapped[str] = mapped_column(
        String(255),
        unique=True
    )

    provider: Mapped[str] = mapped_column(String(50))

    encrypted_refresh_token: Mapped[bytes | None] = mapped_column(deferred=True)

    next_sync_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    last_sync_job_id: Mapped[UUID | None]

    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        server_default=func.now()
    )

    user: Mapped["User"] = relationship(
        back_populates="email_accounts"
    )

    messages: Mapped[list["EmailMessage"]] = relationship(back_populates="account")
