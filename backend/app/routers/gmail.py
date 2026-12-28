from datetime import datetime, timezone
from uuid import UUID

from fastapi import APIRouter, Depends, Path, Query, Response
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.database import get_db
from app.models import EmailAccount, User
from app.schemas.gmail import (
    GmailAccountStatus, GmailMessage, InboxJob, IndexSyncResult, ScheduleUpdate, SyncResult, SyncSchedule,
)
from app.services.email_storage import save_messages
from app.services.gmail_access import select_account
from app.services.gmail_messages import list_inbox
from app.services.inbox_indexing import sync_and_index
from app.services.inbox_jobs import SYNC_INTERVAL, get_job, latest_status, queue_inbox
from app.services.oauth_session_service import current_user

router = APIRouter(prefix="/gmail", tags=["Gmail"])


@router.get("/accounts", response_model=list[GmailAccountStatus])
def gmail_accounts(
    response: Response,
    user: User = Depends(current_user),
    db: Session = Depends(get_db),
):
    """List connected Gmail accounts and recent background sync status without contacting Google."""
    response.headers["Cache-Control"] = "private, no-store"
    user_id = user.id
    accounts = db.execute(select(
        EmailAccount.id, EmailAccount.email_address,
        EmailAccount.next_sync_at, EmailAccount.last_sync_job_id,
    ).where(
        EmailAccount.user_id == user_id,
        func.lower(EmailAccount.provider) == "gmail",
        EmailAccount.encrypted_refresh_token.is_not(None),
    ).order_by(EmailAccount.id)).all()
    db.close()
    return [
        GmailAccountStatus(
            account_id=row.id,
            email_address=row.email_address,
            auto_sync=row.next_sync_at is not None,
            sync_status=latest_status(user_id, row.id, row.last_sync_job_id),
        )
        for row in accounts
    ]


@router.get("/messages", response_model=list[GmailMessage])
def get_messages(
    response: Response,
    account_id: int | None = Query(None, gt=0),
    user: User = Depends(current_user),
    db: Session = Depends(get_db),
):
    response.headers["Cache-Control"] = "private, no-store"
    account = select_account(db, user.id, account_id)
    encrypted_token = account.encrypted_refresh_token
    db.close()  # Release the database connection before contacting Google.
    return list_inbox(encrypted_token)


@router.post("/sync", response_model=SyncResult)
def sync_messages(
    account_id: int | None = Query(None, gt=0),
    user: User = Depends(current_user),
    db: Session = Depends(get_db),
):
    """Save up to ten recent inbox previews, skipping previously saved messages."""
    account = select_account(db, user.id, account_id)
    selected_id = account.id
    encrypted_token = account.encrypted_refresh_token
    db.close()  # Release the connection during Gmail requests.

    messages = list_inbox(encrypted_token)
    saved = save_messages(db, selected_id, messages)
    return SyncResult(
        fetched=len(messages),
        saved=saved,
        skipped=len(messages) - saved,
    )


@router.post("/sync-and-index", response_model=IndexSyncResult)
def prepare_inbox(
    response: Response,
    account_id: int | None = Query(None, gt=0),
    user: User = Depends(current_user),
    db: Session = Depends(get_db),
):
    """Save and index up to ten recent inbox bodies. Save and index their PDF attachments too."""
    response.headers["Cache-Control"] = "private, no-store"
    return sync_and_index(db, user.id, account_id)


@router.post("/jobs", response_model=InboxJob, status_code=202)
def start_inbox_job(
    response: Response,
    pages: int = Query(1, ge=1, le=5, description="Inbox pages of up to 10 messages each."),
    account_id: int | None = Query(None, gt=0),
    user: User = Depends(current_user),
    db: Session = Depends(get_db),
):
    """Queue a single inbox sync and indexing run."""
    account = select_account(db, user.id, account_id)
    job = queue_inbox(user.id, account.id, pages=pages)
    response.headers["Cache-Control"] = "private, no-store"
    response.headers["Location"] = f"/gmail/jobs/{job.job_id}"
    return job


@router.get("/jobs/{job_id}", response_model=InboxJob)
def inbox_job_status(
    job_id: UUID,
    response: Response,
    user: User = Depends(current_user),
):
    """Read this user's inbox job status and final counts."""
    response.headers["Cache-Control"] = "private, no-store"
    return get_job(user.id, job_id)


def schedule_status(account: EmailAccount) -> SyncSchedule:
    return SyncSchedule(
        account_id=account.id,
        enabled=account.next_sync_at is not None,
        next_sync_at=account.next_sync_at,
        last_job_id=account.last_sync_job_id,
        interval_minutes=int(SYNC_INTERVAL.total_seconds() / 60),
    )


@router.get("/accounts/{account_id}/schedule", response_model=SyncSchedule)
def get_schedule(
    response: Response,
    account_id: int = Path(gt=0),
    user: User = Depends(current_user),
    db: Session = Depends(get_db),
):
    """Read the selected account's automatic inbox sync settings."""
    response.headers["Cache-Control"] = "private, no-store"
    return schedule_status(select_account(db, user.id, account_id))


@router.put("/accounts/{account_id}/schedule", response_model=SyncSchedule)
def update_schedule(
    settings: ScheduleUpdate,
    response: Response,
    account_id: int = Path(gt=0),
    user: User = Depends(current_user),
    db: Session = Depends(get_db),
):
    """Enable or disable recurring body imports and local indexing."""
    response.headers["Cache-Control"] = "private, no-store"
    account = select_account(db, user.id, account_id)
    if settings.enabled and account.next_sync_at is None:
        account.next_sync_at = datetime.now(timezone.utc)
    elif not settings.enabled:
        account.next_sync_at = None
        account.last_sync_job_id = None
    result = schedule_status(account)
    db.commit()
    return result
