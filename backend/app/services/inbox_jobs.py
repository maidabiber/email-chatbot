import logging
from datetime import datetime, timedelta, timezone
from typing import Literal
from uuid import UUID, uuid4

from celery import Celery
from fastapi import HTTPException
from kombu.exceptions import OperationalError
from redis import Redis
from redis.exceptions import RedisError

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.database import SessionLocal
from app.models import EmailAccount, User
from app.schemas.gmail import InboxJob, JobStatus
from app.services.inbox_indexing import sync_and_index

logger = logging.getLogger(__name__)
JOB_TTL = 3600
jobs = Redis(host="127.0.0.1", port=6380, db=2, decode_responses=True,
             socket_connect_timeout=2, socket_timeout=2)
celery_app = Celery("inbox", broker="redis://127.0.0.1:6380/1")
celery_app.conf.update(
    task_default_queue="inbox",
    task_ignore_result=True,
    task_serializer="json",
    accept_content=["json"],
    worker_prefetch_multiplier=1,
    broker_transport_options={"socket_connect_timeout": 2, "max_retries": 0},
)


def job_key(user_id: int, job_id: UUID) -> str:
    return f"inbox:{user_id}:{job_id}"


def latest_key(user_id: int, account_id: int) -> str:
    return f"inbox:latest:{user_id}:{account_id}"


def latest_status(
    user_id: int, account_id: int, scheduled_id: UUID | None
) -> JobStatus | Literal["unavailable"] | None:
    """Look up recent jobs without changing the scheduler's own job pointer."""
    try:
        pointer = jobs.get(latest_key(user_id, account_id))
        job_id = UUID(pointer) if pointer else scheduled_id
        if job_id is None:
            return None
        job = get_job(user_id, job_id)
        if job.account_id != account_id or job.job_id != job_id:
            return "unavailable"
        return job.status
    except HTTPException as exc:
        return None if exc.status_code == 404 else "unavailable"
    except (RedisError, ValueError):
        return "unavailable"


def queue_inbox(user_id: int, account_id: int, *, pages: int = 1, scheduled: bool = False) -> InboxJob:
    job = InboxJob(job_id=uuid4(), account_id=account_id, status="queued", pages=pages, scheduled=scheduled)
    key = job_key(user_id, job.job_id)
    try:
        jobs.set(key, job.model_dump_json(), ex=JOB_TTL)
        run_inbox.apply_async(
            args=(user_id, account_id), task_id=str(job.job_id), expires=JOB_TTL, retry=False
        )
    except (RedisError, OperationalError, OSError):
        raise HTTPException(503, "Inbox queue unavailable.") from None
    try:
        jobs.set(latest_key(user_id, account_id), str(job.job_id), ex=JOB_TTL)
    except RedisError:
        # The job was already published. Do not invite a duplicate submission.
        logger.warning("Could not record the latest inbox job.")
    return job


def get_job(user_id: int, job_id: UUID) -> InboxJob:
    try:
        raw = jobs.get(job_key(user_id, job_id))
    except RedisError:
        raise HTTPException(503, "Job status unavailable.") from None
    if raw is None:
        raise HTTPException(404, "Inbox job not found.")
    return InboxJob.model_validate_json(raw)


@celery_app.task(bind=True, name="inbox.sync_and_index")
def run_inbox(self, user_id: int, account_id: int) -> None:
    job_id = UUID(self.request.id)
    key = job_key(user_id, job_id)
    raw = jobs.get(key)
    if raw is None:
        return
    job = InboxJob.model_validate_json(raw)
    if job.status != "queued" or job.account_id != account_id:
        return
    job.status = "running"
    if not jobs.set(key, job.model_dump_json(), ex=JOB_TTL, xx=True):
        return

    try:
        with SessionLocal() as db:
            user = db.get(User, user_id)
            if user is None or user.deleted_at is not None or not user.google_sub:
                raise HTTPException(403, "Account unavailable.")
            if job.scheduled:
                # Wait for dispatch to commit and skip jobs disabled while queued.
                active = db.scalar(select(EmailAccount).where(
                    EmailAccount.id == account_id,
                    EmailAccount.user_id == user_id,
                ).with_for_update())
                if not active or active.next_sync_at is None or active.last_sync_job_id != job_id:
                    job.status = "cancelled"
                    jobs.set(key, job.model_dump_json(), ex=JOB_TTL, xx=True)
                    return
            job.result = sync_and_index(db, user_id, account_id, pages=job.pages)
            job.status = "partial" if job.result.failed_email_ids or job.result.pdfs_failed else "completed"
    except Exception as exc:
        # Keep credentials, database errors and message text out of job results.
        logger.warning("Inbox job %s failed (%s)", job_id, type(exc).__name__)
        job.status = "failed"
        job.error = "Inbox processing failed. Check the Gmail connection and local model."
    jobs.set(key, job.model_dump_json(), ex=JOB_TTL, xx=True)


SYNC_INTERVAL = timedelta(minutes=15)
celery_app.conf.beat_schedule = {
    "check-inbox-schedules": {
        "task": "inbox.dispatch_due",
        "schedule": 60.0,
        "options": {"expires": 55},
    }
}


def dispatch_due(db: Session, now: datetime) -> int:
    """Lock due accounts until the next run and job ID have been recorded."""
    due = select(EmailAccount).join(EmailAccount.user).where(
        EmailAccount.next_sync_at <= now,
        EmailAccount.encrypted_refresh_token.is_not(None),
        func.lower(EmailAccount.provider) == "gmail",
        User.deleted_at.is_(None),
        User.google_sub.is_not(None),
    ).order_by(EmailAccount.id).with_for_update(of=EmailAccount, skip_locked=True)
    count = 0
    for account in db.scalars(due):
        if account.last_sync_job_id:
            try:
                previous = get_job(account.user_id, account.last_sync_job_id)
            except HTTPException as exc:
                if exc.status_code != 404:
                    raise
            else:
                if previous.status in ("queued", "running"):
                    continue
        job = queue_inbox(account.user_id, account.id, scheduled=True)
        account.next_sync_at = now + SYNC_INTERVAL
        account.last_sync_job_id = job.job_id
        count += 1
    return count


@celery_app.task(name="inbox.dispatch_due")
def dispatch_scheduled_inboxes() -> int:
    with SessionLocal.begin() as db:
        return dispatch_due(db, datetime.now(timezone.utc))
