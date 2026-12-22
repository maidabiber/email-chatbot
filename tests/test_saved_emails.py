from datetime import datetime, timezone
from unittest import TestCase
from unittest.mock import patch

from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import Session
from sqlalchemy.pool import StaticPool

from app.database import Base, get_db
from app.main import app
from app.models import EmailAccount, EmailMessage, User
from app.services import oauth_session_service


class SavedEmailTests(TestCase):
    def setUp(self):
        engine = create_engine("sqlite://", poolclass=StaticPool,
                               connect_args={"check_same_thread": False})
        self.addCleanup(engine.dispose)
        Base.metadata.create_all(engine)
        db = self.enterContext(Session(engine))
        app.dependency_overrides[get_db] = lambda: db
        self.addCleanup(app.dependency_overrides.pop, get_db)
        self.client = self.enterContext(TestClient(app))
        self.login = self.enterContext(patch.object(
            oauth_session_service.client, "get", return_value="1"
        ))
        self.client.cookies.set("app_session", "test")
        self.enterContext(patch("requests.adapters.HTTPAdapter.send",
                                side_effect=AssertionError("Unexpected HTTP request")))
        for uid in (1, 2, 3):
            db.add(User(id=uid, name="Test", google_sub=str(uid), email=f"{uid}@example.com"))
        for aid, uid in [(1, 1), (2, 1), (3, 2)]:
            db.add(EmailAccount(id=aid, user_id=uid, provider="gmail",
                                email_address=f"account{aid}@example.com"))
        previews = {
            1: ("Interview invitation", "hr@example.com", "Bring your CV"),
            2: ("Schedule", "interviews@example.com", "Meeting at noon"),
            3: ("Reminder", "team@example.com", "Interview tomorrow"),
            4: ("Private interview", "other@example.com", "Confidential"),
        }
        for mid, aid, day in [(1, 1, 2), (2, 2, 2), (3, 1, 1), (4, 3, 3)]:
            subject, sender, snippet = previews[mid]
            db.add(EmailMessage(
                id=mid, email_account_id=aid, gmail_message_id=f"gmail-{mid}",
                received_at=datetime(2026, 1, day, tzinfo=timezone.utc),
                subject=subject, sender=sender, snippet=snippet,
            ))
        db.commit()

    def test_owner_and_order(self):
        response = self.client.get("/emails")
        self.assertEqual(response.status_code, 200)
        self.assertIn("no-store", response.headers["cache-control"])
        self.assertEqual([m["id"] for m in response.json()], [2, 1, 3])
        self.assertEqual(self.client.get("/emails?account_id=3").json(), [])
        self.login.return_value = "3"
        self.assertEqual(self.client.get("/emails").json(), [])

    def test_filter_and_pagination(self):
        result = self.client.get("/emails?account_id=1&limit=1&offset=1")
        self.assertEqual([m["id"] for m in result.json()], [3])
        self.assertEqual(self.client.get("/emails?offset=3").json(), [])

    def test_search_matches_each_field_and_only_owned_messages(self):
        for query, expected in [
            ("  INVITATION ", [1]),
            ("interviews@", [2]),
            ("tomorrow", [3]),
            ("interview", [2, 1, 3]),
            ("confidential", []),
        ]:
            with self.subTest(query=query):
                result = self.client.get("/emails", params={"q": query})
                self.assertEqual(result.status_code, 200)
                self.assertEqual([m["id"] for m in result.json()], expected)

    def test_search_before_pagination_with_account_filter(self):
        result = self.client.get("/emails?q=team&account_id=1&limit=1")
        self.assertEqual([m["id"] for m in result.json()], [3])
        self.assertEqual(self.client.get("/emails?q=team&account_id=2").json(), [])

    def test_search_treats_sql_wildcards_as_text(self):
        for query in ("%", "_"):
            self.assertEqual(self.client.get("/emails", params={"q": query}).json(), [])

    def test_invalid_search(self):
        for query in ("", "   ", "a" * 201):
            result = self.client.get("/emails", params={"q": query})
            self.assertEqual(result.status_code, 422)

    def test_login_and_validation(self):
        for query in ("limit=0", "limit=101", "offset=-1", "account_id=0"):
            self.assertEqual(self.client.get("/emails?" + query).status_code, 422)
        self.client.cookies.clear()
        self.assertEqual(self.client.get("/emails").status_code, 401)

    def test_get_saved_preview_by_local_id(self):
        response = self.client.get("/emails/2")
        self.assertEqual(response.status_code, 200)
        self.assertIn("no-store", response.headers["cache-control"])
        self.assertEqual(response.json()["id"], 2)
        self.assertEqual(response.json()["gmail_message_id"], "gmail-2")
        self.assertEqual(response.json()["subject"], "Schedule")
        self.assertEqual(response.json()["snippet"], "Meeting at noon")

    def test_other_users_message_looks_missing(self):
        for email_id in (4, 999):
            response = self.client.get(f"/emails/{email_id}")
            self.assertEqual(response.status_code, 404)
            self.assertEqual(response.json(), {"detail": "Email not found."})

    def test_get_saved_preview_requires_login_and_positive_id(self):
        for value in ("0", "-1", "abc"):
            self.assertEqual(self.client.get(f"/emails/{value}").status_code, 422)
        self.client.cookies.clear()
        self.assertEqual(self.client.get("/emails/1").status_code, 401)
