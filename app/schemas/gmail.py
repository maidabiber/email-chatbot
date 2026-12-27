from datetime import datetime
from typing import Literal
from uuid import UUID

from pydantic import BaseModel, Field


class GmailMessage(BaseModel):
    id: str
    subject: str
    sender: str
    date: datetime
    snippet: str


class SyncResult(BaseModel):
    fetched: int
    saved: int
    skipped: int


class IndexSyncResult(SyncResult):
    bodies_saved: int = 0
    ready: int = 0
    empty: int = 0
    failed_email_ids: list[int] = Field(default_factory=list)


class InboxJob(BaseModel):
    job_id: UUID
    account_id: int
    status: Literal["queued", "running", "completed", "partial", "failed"]
    result: IndexSyncResult | None = None
    error: str | None = None
