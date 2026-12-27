import logging
from uuid import UUID, uuid4

from celery import Celery
from fastapi import HTTPException
from kombu.exceptions import OperationalError
from redis import Redis
from redis.exceptions import RedisError

from app.database import SessionLocal
from app.models import User
from app.schemas.gmail import InboxJob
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


def queue_inbox(user_id: int, account_id: int) -> InboxJob:
    job = InboxJob(job_id=uuid4(), account_id=account_id, status="queued")
    key = job_key(user_id, job.job_id)
    try:
        jobs.set(key, job.model_dump_json(), ex=JOB_TTL)
        run_inbox.apply_async(
            args=(user_id, account_id), task_id=str(job.job_id), expires=JOB_TTL, retry=False
        )
    except (RedisError, OperationalError, OSError):
        raise HTTPException(503, "Inbox queue unavailable.") from None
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
            job.result = sync_and_index(db, user_id, account_id)
            job.status = "partial" if job.result.failed_email_ids else "completed"
    except Exception as exc:
        # Keep credentials, database errors and message text out of job results.
        logger.warning("Inbox job %s failed (%s)", job_id, type(exc).__name__)
        job.status = "failed"
        job.error = "Inbox processing failed. Check the Gmail connection and local model."
    jobs.set(key, job.model_dump_json(), ex=JOB_TTL, xx=True)
