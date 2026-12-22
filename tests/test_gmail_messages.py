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
                if item == "gone":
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
