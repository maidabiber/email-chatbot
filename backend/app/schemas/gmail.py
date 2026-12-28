from datetime import datetime
from typing import Literal
from uuid import UUID

from pydantic import BaseModel, Field, StrictBool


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
    pdfs_ready: int = 0
    pdfs_empty: int = 0
    pdfs_failed: int = 0
    failed_email_ids: list[int] = Field(default_factory=list)


JobStatus = Literal["queued", "running", "completed", "partial", "failed", "cancelled"]


class GmailAccountStatus(BaseModel):
    account_id: int
    email_address: str
    auto_sync: bool
    sync_status: JobStatus | Literal["unavailable"] | None


class InboxJob(BaseModel):
    job_id: UUID
    account_id: int
    status: JobStatus
    pages: int = Field(default=1, ge=1, le=5)
    scheduled: bool = False
    result: IndexSyncResult | None = None
    error: str | None = None


class ScheduleUpdate(BaseModel):
    enabled: StrictBool


class SyncSchedule(BaseModel):
    account_id: int
    enabled: bool
    next_sync_at: datetime | None
    last_job_id: UUID | None
    interval_minutes: int
