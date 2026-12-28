import json
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase
from unittest.mock import patch
from urllib.parse import parse_qs, urlsplit

from cryptography.fernet import Fernet
from fastapi.testclient import TestClient
from requests import Response, Timeout
from sqlalchemy import create_engine, select
from sqlalchemy.orm import Session
from sqlalchemy.pool import StaticPool

from app.database import Base, get_db
from app.main import app
from app.models import EmailAccount, EmailMessage, User
from app.services import gmail_access, oauth_session_service


class InboxTests(TestCase):
    def setUp(self):
        engine = create_engine("sqlite://", poolclass=StaticPool,
                               connect_args={"check_same_thread": False})
        self.addCleanup(engine.dispose)
        Base.metadata.create_all(engine)
        self.db = self.enterContext(Session(engine))
        app.dependency_overrides[get_db] = lambda: self.db
        self.addCleanup(app.dependency_overrides.pop, get_db)
        self.client = self.enterContext(TestClient(app))
        self.enterContext(patch.object(oauth_session_service.client, "get", return_value="1"))
        self.client.cookies.set("app_session", "example")

        key = Fernet.generate_key()
        self.enterContext(patch.dict("os.environ", GMAIL_TOKEN_KEY=key.decode()))
        self.token = Fernet(key).encrypt(b"test-refresh")
        temp = self.enterContext(TemporaryDirectory())
        path = Path(temp) / "client.json"
        path.write_text(json.dumps({"web": {"client_id": "test", "client_secret": "fake"}}))
        self.enterContext(patch.object(gmail_access, "CREDENTIALS_PATH", path))
        self.db.add_all([
            User(id=1, name="Alice", google_sub="a", email="alice@example.com"),
            User(id=2, name="Bob", google_sub="b", email="bob@example.com"),
        ])
        self.account(1, 1)
        self.account(2, 2)
        self.items = ["1", "2"]
        self.send = self.enterContext(patch("requests.adapters.HTTPAdapter.send"))
        self.send.side_effect = self.reply

    def account(self, account_id, user_id, linked=True):
        self.db.add(EmailAccount(
            id=account_id, user_id=user_id, provider="gmail",
            email_address=f"mail{account_id}@example.com",
            encrypted_refresh_token=self.token if linked else None,
        ))
        self.db.commit()

    @patch("app.services.inbox_jobs.jobs")
    def test_account_status_lists_only_owned_connections_and_never_calls_google(self, jobs):
        self.account(3, 1, linked=False)
        self.account(4, 1)
        self.account(5, 1)
        self.db.get(EmailAccount, 5).provider = "outlook"
        self.db.commit()
        jobs.get.return_value = None
        self.client.put("/gmail/accounts/4/schedule", json={"enabled": True})
        response = self.client.get("/gmail/accounts")
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.headers["cache-control"], "private, no-store")
        self.assertEqual(response.json(), [
            {"account_id": 1, "email_address": "mail1@example.com", "auto_sync": False, "sync_status": None},
            {"account_id": 4, "email_address": "mail4@example.com", "auto_sync": True, "sync_status": None},
        ])
        self.send.assert_not_called()
        self.client.cookies.clear()
        self.assertEqual(self.client.get("/gmail/accounts").status_code, 401)

    @patch("app.services.inbox_jobs.jobs")
    def test_job_status_failure_keeps_account_visible(self, jobs):
        from redis.exceptions import RedisError
        jobs.get.side_effect = RedisError("private")
        result = self.client.get("/gmail/accounts")
        self.assertEqual(result.json()[0]["sync_status"], "unavailable")
        self.assertNotIn("private", result.text)

    @patch("app.services.vector_storage.embed", return_value=[0.5] * 384)
    @patch("app.services.attachments.fetch_json")
    def test_automatic_import_reuses_pdf_and_skips_unrelated_files(self, download, encode):
        from base64 import urlsafe_b64encode
        from app.models import ChunkVector, EmailAttachment
        from tests.test_pdf_text import sample_pdf

        self.items = ["1"]
        pdf = sample_pdf()
        download.return_value = {"data": urlsafe_b64encode(pdf).decode()}
        parts = [
            {"partId": "1", "mimeType": "image/png", "filename": "icon.png",
             "body": {"size": 12, "attachmentId": "image"}},
            {"partId": "2", "mimeType": "application/pdf", "filename": "bad.pdf",
             "body": {"size": 3, "data": "YmFk"}},
            {"partId": "3", "mimeType": "application/pdf", "filename": "invoice.pdf",
             "body": {"size": len(pdf), "attachmentId": "invoice"}},
        ]

        def reply(request, **kwargs):
            response = self.reply(request, **kwargs)
            if "format=full" in request.url:
                response._content = json.dumps({"payload": {
                    "mimeType": "multipart/mixed", "parts": parts
                }}).encode()
            return response

        self.send.side_effect = reply
        path = "/gmail/sync-and-index"
        for _ in range(2):
            result = self.client.post(path).json()
            self.assertEqual((result["pdfs_ready"], result["pdfs_failed"], result["empty"]), (1, 1, 1))
        download.assert_called_once()
        self.assertTrue(download.call_args.args[1].endswith("/attachments/invoice"))
        encode.assert_called_once_with("Invoice 123")
        vector = self.db.scalars(select(ChunkVector)).one()
        self.assertEqual((vector.source_key, vector.page), ("3", 1))
        self.assertEqual(self.db.scalars(select(EmailAttachment)).one().filename, "invoice.pdf")

    @patch("app.services.vector_storage.embed", return_value=[0.5] * 384)
    def test_pdf_backfill_for_an_existing_body_only_needs_one_scan(self, encode):
        from base64 import urlsafe_b64encode
        from tests.test_pdf_text import sample_pdf

        self.items = ["1"]
        self.client.post("/gmail/sync")
        self.db.scalar(select(EmailMessage)).body = "Existing text"
        self.db.commit()
        pdf = sample_pdf()
        source = ("https://gmail.googleapis.com/example", {
            "partId": "1", "mimeType": "application/pdf", "filename": "old.pdf",
            "body": {"size": len(pdf), "data": urlsafe_b64encode(pdf).decode()},
        })
        with patch("app.services.inbox_indexing.message_payload", return_value=source) as fetch:
            for _ in range(2):
                result = self.client.post("/gmail/sync-and-index").json()
                self.assertEqual((result["bodies_saved"], result["ready"], result["pdfs_ready"]), (0, 1, 1))
            fetch.assert_called_once()
        self.assertEqual(encode.call_count, 2)

    def test_page_limits(self):
        for pages in (0, 6):
            self.assertEqual(self.client.post(f"/gmail/jobs?pages={pages}").status_code, 422)

    @patch("app.services.gmail_messages.fetch_json")
    def test_page_tokens_and_overlapping_results(self, fetch):
        from app.services.gmail_messages import inbox_ids

        first = {"messages": [{"id": "1"}], "nextPageToken": "next"}
        fetch.side_effect = [first, first, {"messages": [{"id": "1"}, {"id": "2"}]}]
        self.assertEqual(list(inbox_ids(None, 1)), ["1"])
        self.assertEqual(list(inbox_ids(None, 5)), ["1", "2"])
        self.assertNotIn("pageToken", fetch.call_args_list[1].args[2])
        self.assertEqual(fetch.call_args.args[2]["pageToken"], "next")

    def reply(self, request, **kwargs):
        url = urlsplit(request.url)
        params = parse_qs(url.query)
        response = Response()
        response.request = request
        response.url = request.url
        response.status_code = 200
        if url.hostname == "oauth2.googleapis.com":
            self.assertEqual(parse_qs(request.body.decode())["refresh_token"], ["test-refresh"])
            data = {"access_token": "test-access", "expires_in": 3600, "token_type": "Bearer"}
        else:
            self.assertEqual(url.hostname, "gmail.googleapis.com")
            self.assertEqual(request.headers["Authorization"], "Bearer test-access")
            if url.path.endswith("/messages"):
                self.assertEqual(params["labelIds"], ["INBOX"])
                self.assertEqual(params["maxResults"], ["10"])
                data = {"messages": [{"id": i} for i in self.items]} if self.items else {}
            else:
                item = url.path.split("/")[-1]
                if params.get("format") == ["full"]:
                    data = {"payload": {"mimeType": "text/plain", "body": {"data": "SGVsbG8="}}}
                elif item == "gone":
                    response.status_code = 404
                    data = {}
                else:
                    data = {"id": item, "internalDate": str(int(item) * 1000),
                            "snippet": "Preview", "payload": {"headers": [
                                {"name": "from", "value": "sender@example.com"},
                                {"name": "SUBJECT", "value": "=?UTF-8?B?SGVsbG8=?="},
                            ]}}
        response._content = json.dumps(data).encode()
        return response

    def test_inbox(self):
        result = self.client.get("/gmail/messages")
        self.assertEqual(result.status_code, 200, result.text)
        self.assertIn("no-store", result.headers["cache-control"])
        self.assertEqual([m["id"] for m in result.json()], ["2", "1"])
        self.assertEqual(result.json()[0], {
            "id": "2", "sender": "sender@example.com", "subject": "Hello",
            "snippet": "Preview", "date": "1970-01-01T00:00:02Z",
        })

    def test_no_cross_account_or_anonymous_access(self):
        self.account(3, 1, linked=False)
        for account_id in (2, 3, 999):
            self.assertEqual(self.client.get(f"/gmail/messages?account_id={account_id}").status_code, 404)
        self.client.cookies.clear()
        self.assertEqual(self.client.get("/gmail/messages").status_code, 401)
        self.send.assert_not_called()

    def test_multiple_accounts(self):
        self.account(3, 1)
        self.assertEqual(self.client.get("/gmail/messages").status_code, 400)
        self.send.assert_not_called()
        self.assertEqual(self.client.get("/gmail/messages?account_id=3").status_code, 200)

    def test_empty_inbox_and_disappearing_message(self):
        self.items = []
        self.assertEqual(self.client.get("/gmail/messages").json(), [])
        self.items = ["gone", "2"]
        self.assertEqual(len(self.client.get("/gmail/messages").json()), 1)

    def test_limit(self):
        self.items = [str(i) for i in range(12)]
        self.assertEqual(len(self.client.get("/gmail/messages").json()), 10)

    def test_timeout(self):
        def fail(request, **kwargs):
            if urlsplit(request.url).hostname == "gmail.googleapis.com":
                raise Timeout()
            return self.reply(request, **kwargs)

        self.send.side_effect = fail
        self.assertEqual(self.client.get("/gmail/messages").status_code, 504)

    def test_revoked_token(self):
        response = Response()
        response.status_code = 400
        response._content = b'{"error":"invalid_grant","error_description":"private detail"}'
        self.send.side_effect = None
        self.send.return_value = response
        result = self.client.get("/gmail/messages")
        self.assertEqual(result.status_code, 403)
        self.assertNotIn("private detail", result.text)
        self.send.assert_called_once()

    def test_invalid_encryption_key(self):
        with patch.dict("os.environ", GMAIL_TOKEN_KEY=Fernet.generate_key().decode()):
            result = self.client.get("/gmail/messages")
        self.assertEqual(result.status_code, 503)
        self.send.assert_not_called()

    def test_sync_is_idempotent(self):
        self.assertEqual(self.client.get("/gmail/messages").status_code, 200)
        self.assertIsNone(self.db.scalar(select(EmailMessage)))
        for expected in [
            {"fetched": 2, "saved": 2, "skipped": 0},
            {"fetched": 2, "saved": 0, "skipped": 2},
        ]:
            result = self.client.post("/gmail/sync")
            self.assertEqual(result.status_code, 200, result.text)
            self.assertEqual(result.json(), expected)
        self.items = ["2", "3"]
        self.assertEqual(self.client.post("/gmail/sync").json(),
                         {"fetched": 2, "saved": 1, "skipped": 1})
        rows = self.db.scalars(select(EmailMessage)).all()
        self.assertEqual(len(rows), 3)
        self.assertTrue(all(row.email_account_id == 1 for row in rows))

    def test_sync_access_control(self):
        self.account(3, 1)
        for url, status in [("/gmail/sync", 400), ("/gmail/sync?account_id=2", 404),
                            ("/gmail/sync?account_id=0", 422)]:
            self.assertEqual(self.client.post(url).status_code, status)
        self.client.cookies.clear()
        self.assertEqual(self.client.post("/gmail/sync").status_code, 401)
        self.send.assert_not_called()

    def test_sync_empty_and_selected_account(self):
        self.account(3, 1)
        self.items = []
        path = "/gmail/sync?account_id=3"
        self.assertEqual(self.client.post(path).json(), {"fetched": 0, "saved": 0, "skipped": 0})
        self.items = ["1"]
        self.assertEqual(self.client.post(path).json()["saved"], 1)
        self.assertEqual(self.db.scalar(select(EmailMessage.email_account_id)), 3)

    def test_failed_fetch_does_not_write_a_partial_batch(self):
        def fail_second(request, **kwargs):
            if urlsplit(request.url).path.endswith("/messages/2"):
                raise Timeout()
            return self.reply(request, **kwargs)

        self.send.side_effect = fail_second
        self.assertEqual(self.client.post("/gmail/sync").status_code, 504)
        self.assertIsNone(self.db.scalar(select(EmailMessage)))

    @patch("app.services.vector_storage.embed", return_value=[0.5] * 384)
    def test_prepare_inbox_resumes_from_previews_and_reuses_vectors(self, encode):
        self.client.post("/gmail/sync")
        self.send.reset_mock()
        path = "/gmail/sync-and-index"
        result = self.client.post(path)
        self.assertEqual(result.status_code, 200, result.text)
        self.assertIn("no-store", result.headers["cache-control"])
        self.assertEqual(result.json(), {
            "fetched": 2, "saved": 0, "skipped": 2, "bodies_saved": 2,
            "ready": 2, "empty": 0, "failed_email_ids": [],
            "pdfs_ready": 0, "pdfs_empty": 0, "pdfs_failed": 0,
        })
        self.assertEqual(encode.call_count, 2)
        urls = [call.args[0].url for call in self.send.call_args_list]
        self.assertEqual(sum("oauth2.googleapis.com" in url for url in urls), 1)
        self.assertEqual(sum("format=full" in url for url in urls), 2)
        self.send.reset_mock()
        encode.reset_mock()
        again = self.client.post(path).json()
        self.assertEqual((again["bodies_saved"], again["ready"]), (0, 2))
        self.assertFalse(any("format=full" in call.args[0].url for call in self.send.call_args_list))
        encode.assert_not_called()

    @patch("app.services.vector_storage.embed", return_value=[0.5] * 384)
    def test_prepare_inbox_retries_only_missing_work(self, encode):
        path = "/gmail/sync-and-index"

        def timeout_once(request, **kwargs):
            if "format=full" in request.url and urlsplit(request.url).path.endswith("/2"):
                raise Timeout()
            return self.reply(request, **kwargs)

        self.send.side_effect = timeout_once
        result = self.client.post(path).json()
        self.assertEqual((result["saved"], result["ready"]), (2, 1))
        failed, = result["failed_email_ids"]
        self.assertEqual(self.db.get(EmailMessage, failed).gmail_message_id, "2")
        self.send.side_effect = self.reply
        result = self.client.post(path).json()
        self.assertEqual((result["bodies_saved"], result["ready"]), (1, 2))
        self.assertEqual(encode.call_count, 2)

    @patch("app.services.vector_storage.embed")
    @patch("app.services.inbox_indexing.read_message_body", return_value="")
    def test_prepare_inbox_empty_body_and_account_isolation(self, read, encode):
        self.account(3, 1)
        self.items = ["1"]
        path = "/gmail/sync-and-index"
        self.assertEqual(self.client.post(path).status_code, 400)
        self.assertEqual(self.client.post(path + "?account_id=2").status_code, 404)
        self.assertEqual(self.client.post(path + "?account_id=0").status_code, 422)
        self.send.assert_not_called()
        for aid in (1, 3, 3):
            result = self.client.post(f"{path}?account_id={aid}").json()
            self.assertEqual((result["empty"], result["ready"]), (1, 0))
        self.assertEqual(read.call_count, 2)
        encode.assert_not_called()
        self.client.cookies.clear()
        self.assertEqual(self.client.post(path).status_code, 401)

    @patch("app.services.vector_storage.embed")
    def test_model_failure_keeps_body_for_retry(self, encode):
        from fastapi import HTTPException

        self.items = ["1"]
        path = "/gmail/sync-and-index"
        encode.side_effect = HTTPException(503, "Model offline")
        self.assertEqual(self.client.post(path).status_code, 503)
        encode.side_effect = None
        encode.return_value = [0.5] * 384
        result = self.client.post(path).json()
        self.assertEqual((result["saved"], result["bodies_saved"], result["ready"]), (0, 0, 1))

    @patch("app.services.inbox_jobs.run_inbox.apply_async")
    @patch("app.services.inbox_jobs.jobs")
    def test_queue_and_read_owned_job(self, jobs, publish):
        stored = {}
        jobs.set.side_effect = lambda key, value, **kw: stored.update({key: value})
        jobs.get.side_effect = stored.get
        response = self.client.post("/gmail/jobs")
        self.assertEqual(response.status_code, 202, response.text)
        job = response.json()
        path = response.headers["location"]
        self.assertEqual(path, "/gmail/jobs/" + job["job_id"])
        self.assertEqual(job["status"], "queued")
        self.assertEqual(publish.call_args.kwargs["args"], (1, 1))
        self.assertEqual(publish.call_args.kwargs["task_id"], job["job_id"])
        self.assertEqual(self.client.get(path).json(), job)
        self.assertEqual(self.client.get("/gmail/accounts").json()[0]["sync_status"], "queued")
        stored.pop("inbox:1:" + job["job_id"])
        self.assertIsNone(self.client.get("/gmail/accounts").json()[0]["sync_status"])
        stored["inbox:1:" + job["job_id"]] = json.dumps(job)
        with patch.object(oauth_session_service.client, "get", return_value="2"):
            self.assertEqual(self.client.get(path).status_code, 404)
        self.assertEqual(self.client.post("/gmail/jobs?account_id=2").status_code, 404)
        self.client.cookies.clear()
        self.assertEqual(self.client.get(path).status_code, 401)
        self.assertEqual(self.client.post("/gmail/jobs").status_code, 401)
        publish.assert_called_once()
        self.send.assert_not_called()

    @patch("app.services.inbox_jobs.jobs")
    def test_queue_unavailable(self, jobs):
        from redis.exceptions import RedisError

        jobs.set.side_effect = RedisError("private")
        response = self.client.post("/gmail/jobs")
        self.assertEqual(response.status_code, 503)
        self.assertNotIn("private", response.text)

    def test_schedule_is_opt_in_and_owner_only(self):
        path = "/gmail/accounts/1/schedule"
        self.assertFalse(self.client.get(path).json()["enabled"])
        first = self.client.put(path, json={"enabled": True})
        self.assertEqual(first.status_code, 200, first.text)
        self.assertTrue(first.json()["enabled"])
        self.assertEqual(first.json()["interval_minutes"], 15)
        self.assertIsNotNone(first.json()["next_sync_at"])
        self.assertEqual(self.client.put(path, json={"enabled": "yes"}).status_code, 422)
        self.assertEqual(self.client.put("/gmail/accounts/2/schedule", json={"enabled": True}).status_code, 404)
        self.assertEqual(self.client.get("/gmail/accounts/2/schedule").status_code, 404)
        off = self.client.put(path, json={"enabled": False}).json()
        self.assertIsNone(off["next_sync_at"])
        self.client.cookies.clear()
        self.assertEqual(self.client.put(path, json={"enabled": True}).status_code, 401)
        self.send.assert_not_called()

    @patch("app.services.inbox_jobs.get_job")
    @patch("app.services.inbox_jobs.queue_inbox")
    def test_due_schedule_skips_active_job_and_respects_disable(self, queue, previous):
        from datetime import datetime, timedelta, timezone
        from uuid import uuid4
        from app.services.inbox_jobs import dispatch_due

        path = "/gmail/accounts/1/schedule"
        self.client.put(path, json={"enabled": True})
        queue.return_value.job_id = uuid4()
        now = datetime.now(timezone.utc)
        self.assertEqual(dispatch_due(self.db, now), 1)
        self.db.commit()
        queue.assert_called_once_with(1, 1, scheduled=True)
        status = self.client.get(path).json()
        self.assertEqual(status["last_job_id"], str(queue.return_value.job_id))
        self.assertEqual(self.client.put(path, json={"enabled": True}).json(), status)
        self.assertEqual(dispatch_due(self.db, now + timedelta(minutes=14)), 0)
        later = now + timedelta(minutes=15)
        previous.return_value.status = "running"
        self.assertEqual(dispatch_due(self.db, later), 0)
        previous.return_value.status = "completed"
        self.assertEqual(dispatch_due(self.db, later), 1)
        self.db.commit()
        self.client.put(path, json={"enabled": False})
        self.assertEqual(dispatch_due(self.db, later + timedelta(days=1)), 0)
        self.send.assert_not_called()

    @patch("app.services.inbox_jobs.queue_inbox")
    def test_ineligible_accounts_never_scheduled(self, queue):
        from datetime import datetime, timezone
        from app.services.inbox_jobs import dispatch_due

        now = datetime.now(timezone.utc)
        self.account(3, 1, linked=False)
        self.db.get(EmailAccount, 3).next_sync_at = now
        self.db.get(EmailAccount, 2).next_sync_at = now
        self.db.get(User, 2).deleted_at = now
        self.db.commit()
        self.assertEqual(dispatch_due(self.db, now), 0)
        queue.assert_not_called()
