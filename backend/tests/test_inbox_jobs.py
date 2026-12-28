import os
import time
from unittest import TestCase, skipUnless
from unittest.mock import patch
from uuid import uuid4

from app.schemas.gmail import InboxJob, IndexSyncResult
from app.services import inbox_jobs


class WorkerTests(TestCase):
    @patch.object(inbox_jobs, "SessionLocal")
    @patch.object(inbox_jobs, "sync_and_index")
    @patch.object(inbox_jobs, "jobs")
    def test_worker_outcomes(self, jobs, sync, session):
        user = session.return_value.__enter__.return_value.get.return_value
        user.deleted_at = None
        user.google_sub = "example"
        for status, pdf_errors in (("completed", 0), ("partial", 0), ("partial", 1), ("failed", 0)):
            job = InboxJob(job_id=uuid4(), account_id=2, status="queued", pages=2)
            jobs.get.return_value = job.model_dump_json()
            sync.return_value = IndexSyncResult(
                fetched=1, saved=1, skipped=0, pdfs_failed=pdf_errors,
                failed_email_ids=[7] if status == "partial" and not pdf_errors else []
            )
            if status == "failed":
                sync.side_effect = ValueError("private message")
            inbox_jobs.run_inbox.apply(args=(1, 2), task_id=str(job.job_id), throw=True)
            result = InboxJob.model_validate_json(jobs.set.call_args.args[1])
            self.assertEqual(sync.call_args.kwargs["pages"], 2)
            self.assertEqual(result.status, status)
            self.assertNotIn("private message", result.model_dump_json())

    @patch.object(inbox_jobs, "SessionLocal")
    @patch.object(inbox_jobs, "sync_and_index")
    @patch.object(inbox_jobs, "jobs")
    def test_deleted_user_or_expired_job_cannot_read_gmail(self, jobs, sync, session):
        job = InboxJob(job_id=uuid4(), account_id=2, status="queued")
        jobs.get.return_value = None
        inbox_jobs.run_inbox.apply(args=(1, 2), task_id=str(job.job_id), throw=True)
        session.assert_not_called()
        jobs.get.return_value = job.model_dump_json()
        session.return_value.__enter__.return_value.get.return_value = None
        inbox_jobs.run_inbox.apply(args=(1, 2), task_id=str(job.job_id), throw=True)
        sync.assert_not_called()

    @patch.object(inbox_jobs, "SessionLocal")
    @patch.object(inbox_jobs, "sync_and_index")
    @patch.object(inbox_jobs, "jobs")
    def test_disabled_schedule_cancels_queued_work(self, jobs, sync, session):
        db = session.return_value.__enter__.return_value
        db.get.return_value.deleted_at = None
        db.get.return_value.google_sub = "test"
        db.scalar.return_value = None
        job = InboxJob(job_id=uuid4(), account_id=2, status="queued", scheduled=True)
        jobs.get.return_value = job.model_dump_json()
        inbox_jobs.run_inbox.apply(args=(1, 2), task_id=str(job.job_id), throw=True)
        self.assertEqual(InboxJob.model_validate_json(jobs.set.call_args.args[1]).status, "cancelled")
        sync.assert_not_called()


@skipUnless(os.getenv("RUN_REDIS_TESTS") == "1", "Requires local Redis")
class QueueIntegrationTests(TestCase):
    def test_real_worker_with_simulated_inbox(self):
        from celery.contrib.testing.worker import start_worker

        app = inbox_jobs.celery_app
        queue = "test-inbox-" + uuid4().hex
        result = IndexSyncResult(fetched=2, saved=1, skipped=1, ready=2)
        publish = inbox_jobs.run_inbox.apply_async
        with (
            patch.object(inbox_jobs, "SessionLocal") as session,
            patch.object(inbox_jobs, "sync_and_index", return_value=result),
            patch.object(inbox_jobs.run_inbox, "apply_async",
                         side_effect=lambda **kw: publish(queue=queue, **kw)),
            start_worker(app, pool="solo", queues=[queue], perform_ping_check=False,
                         shutdown_timeout=15, without_heartbeat=True),
        ):
            user = session.return_value.__enter__.return_value.get.return_value
            user.deleted_at = None
            user.google_sub = "example"
            job = inbox_jobs.queue_inbox(-101, -102)
            self.addCleanup(inbox_jobs.jobs.delete, inbox_jobs.latest_key(-101, -102))
            self.addCleanup(inbox_jobs.jobs.delete, inbox_jobs.job_key(-101, job.job_id))
            for _ in range(50):
                current = inbox_jobs.get_job(-101, job.job_id)
                if current.status == "completed":
                    break
                time.sleep(0.1)
            self.assertEqual(current.status, "completed")
            self.assertEqual(current.result, result)
            self.assertEqual(inbox_jobs.latest_status(-101, -102, None), "completed")
