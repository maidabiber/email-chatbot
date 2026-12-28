from datetime import datetime, timezone
from unittest import TestCase
from unittest.mock import patch

from fastapi import HTTPException
from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import Session
from sqlalchemy.pool import StaticPool

from app.database import Base, get_db
from app.main import app
from app.models import Conversation, EmailAccount, EmailMessage, User
from app.schemas.chat import ChatResponse, Citation
from app.schemas.email_message import AttachmentInfo
from app.services import oauth_session_service
from app.services.conversation_memory import SearchContext, recent_context
from app.services.conversation_service import save_turn


class SavedEmailTests(TestCase):
    def setUp(self):
        engine = create_engine("sqlite://", poolclass=StaticPool,
                               connect_args={"check_same_thread": False})
        self.addCleanup(engine.dispose)
        Base.metadata.create_all(engine)
        db = self.db = self.enterContext(Session(engine))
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
                                encrypted_refresh_token=f"token-{aid}".encode(),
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

    def test_conversation_list_is_private_and_sorted_by_activity(self):
        for cid, owner, day in [(1, 1, 3), (2, 1, 2), (3, 1, 2), (4, 2, 4)]:
            self.db.add(Conversation(
                id=cid, user_id=owner, title=f"Chat {cid}",
                updated_at=datetime(2026, 1, day, tzinfo=timezone.utc),
            ))
        self.db.commit()
        response = self.client.get("/conversations")
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.headers["cache-control"], "private, no-store")
        self.assertEqual([item["id"] for item in response.json()], [1, 3, 2])
        self.assertEqual(set(response.json()[0]), {"id", "title", "updated_at"})
        page = self.client.get("/conversations?limit=1&offset=1")
        self.assertEqual(page.json(), response.json()[1:2])
        self.login.return_value = "3"
        self.assertEqual(self.client.get("/conversations").json(), [])

    def test_conversation_list_validates_pagination_and_requires_login(self):
        for query in ["limit=0", "limit=101", "offset=-1"]:
            self.assertEqual(self.client.get("/conversations?" + query).status_code, 422)
        self.client.cookies.clear()
        self.assertEqual(self.client.get("/conversations").status_code, 401)

    def test_open_conversation_restores_messages_and_citations_for_owner_only(self):
        reply = ChatResponse(answer="Monday", sources=[Citation(
            email_id=1, subject="Interview", quote="Monday",
            part_id=None, filename=None, page=None,
        )])
        cid = save_turn(self.db, user_id=1, question="When?", response=reply)
        save_turn(self.db, user_id=1, question="Where?", conversation_id=cid,
                  response=ChatResponse(answer="Unknown", sources=[]))
        url = f"/conversations/{cid}"
        result = self.client.get(url)
        self.assertEqual(result.status_code, 200)
        self.assertEqual(result.headers["cache-control"], "private, no-store")
        messages = result.json()["messages"]
        self.assertEqual([m["content"] for m in messages],
                         ["When?", "Monday", "Where?", "Unknown"])
        self.assertEqual([m["role"] for m in messages], ["user", "assistant"] * 2)
        self.assertEqual(messages[1]["sources"], reply.model_dump()["sources"])
        self.login.return_value = "2"
        self.assertEqual(self.client.get(url).status_code, 404)
        self.assertEqual(self.client.get(url).json(), self.client.get(f"{url}0").json())
        self.client.cookies.clear()
        self.assertEqual(self.client.get(url).status_code, 401)

    def test_rename_changes_only_the_title_and_survives_another_turn(self):
        reply = ChatResponse(answer="Monday", sources=[])
        cid = save_turn(self.db, user_id=1, question="When?", response=reply)
        self.db.get(Conversation, cid).updated_at = datetime(2020, 1, 1, tzinfo=timezone.utc)
        self.db.commit()
        url = f"/conversations/{cid}"
        before = self.client.get(url).json()
        result = self.client.patch(url, json={"title": "  Schedule  "})
        self.assertEqual(result.status_code, 200)
        self.assertEqual(result.headers["cache-control"], "private, no-store")
        self.assertEqual(result.json(), self.client.get("/conversations").json()[0])
        self.assertEqual(self.client.get(url).json(), {**before, "title": "Schedule"})
        save_turn(self.db, user_id=1, conversation_id=cid, question="Where?", response=reply)
        self.assertEqual(self.client.get(url).json()["title"], "Schedule")

    def test_rename_rejects_invalid_titles_and_extra_fields(self):
        self.db.add(Conversation(id=7, user_id=1, title="Original"))
        self.db.commit()
        url = "/conversations/7"
        for data in [{}, {"title": "  "}, {"title": None}, {"title": "x" * 201},
                     {"title": "a\nb"}, {"title": "New", "user_id": 2}]:
            self.assertEqual(self.client.patch(url, json=data).status_code, 422)
        self.assertEqual(self.client.get(url).json()["title"], "Original")
        self.assertEqual(self.client.patch(url, json={"title": "x" * 200}).status_code, 200)

    def test_rename_requires_login_and_ownership(self):
        self.db.add(Conversation(id=7, user_id=2, title="Original"))
        self.db.commit()
        for cid in (7, 8):
            result = self.client.patch(f"/conversations/{cid}", json={"title": "New"})
            self.assertEqual(result.status_code, 404)
            self.assertEqual(result.json(), {"detail": "Conversation not found."})
        self.client.cookies.clear()
        self.assertEqual(self.client.patch("/conversations/7", json={"title": "New"}).status_code, 401)
        self.assertEqual(self.db.get(Conversation, 7).title, "Original")

    def test_delete_hides_history_and_blocks_all_access_but_retains_messages(self):
        reply = ChatResponse(answer="Monday", sources=[Citation(
            email_id=1, subject="Workshop", quote="Monday",
            part_id=None, filename=None, page=None,
        )])
        cid = save_turn(self.db, user_id=1, question="When?", response=reply)
        other = save_turn(self.db, user_id=1, question="Where?", response=reply)
        url = f"/conversations/{cid}"
        result = self.client.delete(url)
        self.assertEqual(result.status_code, 204)
        self.assertEqual(result.content, b"")
        self.assertEqual([c["id"] for c in self.client.get("/conversations").json()], [other])
        self.assertEqual(self.client.get(url).status_code, 404)
        self.assertEqual(self.client.patch(url, json={"title": "New"}).status_code, 404)
        self.assertEqual(self.client.delete(url).status_code, 404)
        with patch("app.routers.chat.search_passages") as search:
            result = self.client.post("/chat", json={"question": "Why?", "conversation_id": cid})
            self.assertEqual(result.status_code, 404)
            search.assert_not_called()
        with self.assertRaises(HTTPException) as exc:
            save_turn(self.db, user_id=1, conversation_id=cid, question="Later?", response=reply)
        self.assertEqual(exc.exception.status_code, 404)
        saved = self.db.get(Conversation, cid)
        self.assertIsNotNone(saved.deleted_at)
        self.assertEqual([m.content for m in saved.messages], ["When?", "Monday"])
        self.assertEqual(saved.messages[1].sources, reply.model_dump()["sources"])

    def test_delete_requires_login_and_ownership(self):
        self.db.add(Conversation(id=7, user_id=2, title="Original"))
        self.db.commit()
        for cid in (7, 8):
            result = self.client.delete(f"/conversations/{cid}")
            self.assertEqual(result.status_code, 404)
            self.assertEqual(result.json(), {"detail": "Conversation not found."})
        self.client.cookies.clear()
        self.assertEqual(self.client.delete("/conversations/7").status_code, 401)
        self.assertIsNone(self.db.get(Conversation, 7).deleted_at)

    def test_memory_is_bounded_and_scoped_to_conversation_and_account(self):
        def add(question, ids, cid=None):
            reply = ChatResponse(answer="Unverified answer", sources=[
                Citation(email_id=mid, subject="Meeting", part_id=None,
                         filename=None, page=None, quote="Meeting") for mid in ids
            ])
            return save_turn(self.db, user_id=1, question=question,
                             conversation_id=cid, response=reply)

        cid = add("Too old", [1])
        add("First", [1, 1], cid)
        add("No evidence", [], cid)
        add("Second", [2], cid)
        add("Another conversation", [1])
        context = dict(user_id=1, conversation_id=cid)
        first = SearchContext("First", (1,))
        second = SearchContext("Second", (2,))
        self.assertEqual(recent_context(self.db, **context), [first, second])
        self.assertEqual(recent_context(self.db, account_id=1, **context), [first])
        self.assertEqual(recent_context(self.db, account_id=2, **context), [second])
        add("Foreign or missing sources", [1, 4, 999], cid)
        self.assertEqual(recent_context(self.db, **context), [second])
        with self.assertRaises(HTTPException) as exc:
            recent_context(self.db, user_id=2, conversation_id=cid)
        self.assertEqual(exc.exception.status_code, 404)
        self.assertEqual(self.client.delete(f"/conversations/{cid}").status_code, 204)
        with self.assertRaises(HTTPException) as exc:
            recent_context(self.db, **context)
        self.assertEqual(exc.exception.status_code, 404)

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

    def test_body_uses_linked_account_and_gmail_id(self):
        with patch("app.services.email_body.authorize_gmail") as auth, \
                patch("app.services.email_body.fetch_json") as fetch:
            fetch.return_value = {"payload": {
                "mimeType": "text/plain", "body": {"data": "RnVsbCB0ZXh0"},
            }}
            response = self.client.get("/emails/2/body")
            self.assertEqual(response.status_code, 200, response.text)
            self.assertEqual(response.json(), {"id": 2, "body": "Full text"})
            self.assertIn("no-store", response.headers["cache-control"])
            self.assertEqual(auth.call_args.args[1], b"token-2")
            self.assertTrue(fetch.call_args.args[1].endswith("/messages/gmail-2"))
            self.assertEqual(fetch.call_args.args[2]["format"], "full")

    @patch("app.services.email_body.authorize_gmail")
    def test_body_checks_access_before_contacting_google(self, auth):
        for mid in (4, 999):
            self.assertEqual(self.client.get(f"/emails/{mid}/body").status_code, 404)
        self.assertEqual(self.client.get("/emails/0/body").status_code, 422)
        self.client.cookies.clear()
        self.assertEqual(self.client.get("/emails/1/body").status_code, 401)
        auth.assert_not_called()


    @patch("app.routers.emails.fetch_message_body")
    def test_save_refresh_and_read_local_text(self, fetch):
        path = "/emails/2/body"
        local = path + "?source=local"
        fetch.return_value = "Live"
        self.assertEqual(self.client.get(path).json()["body"], "Live")
        self.assertEqual(self.client.get(local).status_code, 404)
        for text in ("Stored text", "", "Updated text"):
            fetch.return_value = text
            result = self.client.post(path)
            self.assertEqual(result.status_code, 204, result.text)
            fetch.assert_called_with(b"token-2", "gmail-2")
            fetch.reset_mock()
            response = self.client.get(local)
            self.assertEqual(response.json(), {"id": 2, "body": text})
            self.assertIn("no-store", response.headers["cache-control"])
            self.assertNotIn("body", self.client.get("/emails/2").json())
            self.assertNotIn("body", self.client.get("/emails").json()[0])
            fetch.assert_not_called()

        fetch.side_effect = HTTPException(504, "Gmail timed out.")
        self.assertEqual(self.client.post(path).status_code, 504)
        self.assertEqual(self.client.get(local).json()["body"], "Updated text")

    @patch("app.routers.emails.fetch_message_body")
    def test_body_storage_is_private(self, fetch):
        self.login.return_value = "2"
        fetch.return_value = "Private"
        self.assertEqual(self.client.post("/emails/4/body").status_code, 204)
        fetch.reset_mock()
        self.login.return_value = "1"
        path = "/emails/4/body"
        self.assertEqual(self.client.get(path + "?source=local").status_code, 404)
        self.assertEqual(self.client.post(path).status_code, 404)
        self.client.cookies.clear()
        self.assertEqual(self.client.post(path).status_code, 401)
        self.assertEqual(self.client.get(path + "?source=local").status_code, 401)
        fetch.assert_not_called()

    @patch("app.services.attachments.authorize_gmail")
    @patch("app.services.attachments.fetch_json")
    def test_list_nested_attachments(self, fetch, authorize):
        file = {"filename": "report.pdf", "mimeType": "application/pdf",
                "body": {"size": 1024, "attachmentId": "internal"}}
        fetch.return_value = {"payload": {"parts": [
            {"mimeType": "text/plain", "body": {"size": 20}},
            {"parts": [
                {**file, "partId": "1.1"},
                {**file, "partId": "1.2"},
                {**file, "partId": "1.3", "headers": [
                    {"name": "Content-Disposition", "value": "inline"}]},
            ]},
        ]}}
        response = self.client.get("/emails/2/attachments")
        self.assertEqual(response.status_code, 200)
        self.assertIn("no-store", response.headers["cache-control"])
        self.assertEqual(response.json(), [
            {"part_id": key, "filename": "report.pdf",
             "mime_type": "application/pdf", "size_bytes": 1024}
            for key in ("1.1", "1.2")
        ])
        self.assertEqual(authorize.call_args.args[1], b"token-2")
        self.assertTrue(fetch.call_args.args[1].endswith("/messages/gmail-2"))
        self.assertEqual(fetch.call_count, 1)

    @patch("app.services.attachments.authorize_gmail")
    @patch("app.services.attachments.fetch_json")
    def test_empty_and_missing_attachment_list(self, fetch, authorize):
        path = "/emails/2/attachments"
        fetch.return_value = {"payload": {"mimeType": "text/plain"}}
        self.assertEqual(self.client.get(path).json(), [])
        fetch.return_value = {}
        self.assertEqual(self.client.get(path).status_code, 404)
        fetch.return_value = {"payload": {"filename": "bad.pdf"}}
        self.assertEqual(self.client.get(path).status_code, 502)

    @patch("app.services.attachments.authorize_gmail")
    def test_attachment_access_requires_ownership(self, authorize):
        self.assertEqual(self.client.get("/emails/4/attachments").status_code, 404)
        self.client.cookies.clear()
        self.assertEqual(self.client.get("/emails/2/attachments").status_code, 401)
        authorize.assert_not_called()

    @patch("app.services.attachments.authorize_gmail")
    @patch("app.services.attachments.fetch_json")
    def test_download_resolves_external_file_on_owned_message(self, fetch, authorize):
        fetch.side_effect = [{"payload": {
            "partId": "0.1", "filename": "../my file\r\n.pdf", "mimeType": "application/pdf",
            "body": {"attachmentId": "abc/def", "size": 4},
        }}, {"data": "dGVzdA"}]
        result = self.client.get("/emails/2/attachments/0.1/download")
        self.assertEqual(result.content, b"test")
        self.assertEqual(result.headers["content-disposition"],
                         "attachment; filename*=UTF-8''my%20file.pdf")
        self.assertEqual(result.headers["x-content-type-options"], "nosniff")
        self.assertTrue(fetch.call_args.args[1].endswith("/gmail-2/attachments/abc%2Fdef"))

    @patch("app.services.attachments.authorize_gmail")
    @patch("app.services.attachments.fetch_json")
    def test_download_embedded_data_and_size_checks(self, fetch, authorize):
        path = "/emails/2/attachments/1/download"
        payload = {"filename": "note.txt", "partId": "1", "mimeType": "text/plain",
                   "body": {"size": 1, "data": "YQ"}}
        fetch.return_value = {"payload": payload}
        self.assertEqual(self.client.get(path).content, b"a")
        payload["body"] = {"size": 2, "data": "YQ"}
        self.assertEqual(self.client.get(path).status_code, 502)
        payload["body"] = {"size": 11000000, "attachmentId": "large"}
        self.assertEqual(self.client.get(path).status_code, 413)
        self.assertEqual(self.client.get("/emails/2/attachments/large/download").status_code, 404)
        self.assertEqual(self.client.get("/emails/4/attachments/1/download").status_code, 404)
        self.assertEqual(fetch.call_count, 4)

    @patch("app.routers.emails.download_attachment")
    def test_pdf_text_access(self, download):
        from tests.test_pdf_text import sample_pdf

        path = "/emails/2/attachments/1/text"
        self.assertEqual(self.client.get("/emails/4/attachments/1/text").status_code, 404)
        download.assert_not_called()
        download.return_value = (None, sample_pdf())
        response = self.client.get(path)
        self.assertEqual(response.status_code, 200, response.text)
        self.assertIn("no-store", response.headers["cache-control"])
        self.assertEqual(response.json()[0], {"page": 1, "text": "Invoice 123"})
        download.assert_called_once_with(b"token-2", "gmail-2", "1")

    @patch("app.routers.emails.download_attachment")
    def test_saved_pdf_round_trip_and_failed_refresh(self, download):
        from tests.test_pdf_text import sample_pdf

        files = "/emails/2/attachments"
        path = files + "/1.2"
        data = sample_pdf()
        info = AttachmentInfo(part_id="1.2", filename="note.pdf",
                              mime_type="application/pdf", size_bytes=len(data))
        download.return_value = (info, data)
        self.assertEqual(self.client.get(files + "?source=local").json(), [])
        self.assertEqual(self.client.get(path + "/text?source=local").status_code, 404)
        self.assertEqual(self.client.post(path).status_code, 204)
        download.assert_called_once_with(b"token-2", "gmail-2", "1.2")
        download.return_value = (info, b"%PDF-broken")
        self.assertEqual(self.client.post(path).status_code, 422)
        download.reset_mock()
        with patch("app.routers.emails.attachment_source", side_effect=AssertionError), \
                patch("app.routers.emails.extract_pdf_pages", side_effect=AssertionError):
            self.assertEqual(self.client.get(files + "?source=local").json(), [info.model_dump()])
            result = self.client.get(path + "/download?source=local")
            self.assertEqual(result.content, data)
            self.assertIn("no-store", result.headers["cache-control"])
            pages = self.client.get(path + "/text?source=local").json()
            self.assertEqual(pages, [{"page": 1, "text": "Invoice 123"}, {"page": 2, "text": ""}])
        download.assert_not_called()

    @patch("app.routers.emails.download_attachment")
    def test_local_attachment_refresh_and_isolation(self, download):
        info = AttachmentInfo(part_id="1", filename="note.txt", mime_type="text/plain", size_bytes=3)
        for mid, data in [(1, b"old"), (2, b"two"), (1, b"new")]:
            download.return_value = (info, data)
            self.assertEqual(self.client.post(f"/emails/{mid}/attachments/1").status_code, 204)
        for mid, data in [(1, b"new"), (2, b"two")]:
            path = f"/emails/{mid}/attachments"
            self.assertEqual(len(self.client.get(path + "?source=local").json()), 1)
            self.assertEqual(self.client.get(path + "/1/download?source=local").content, data)
            self.assertEqual(self.client.get(path + "/1/text?source=local").status_code, 415)

        download.reset_mock()
        self.login.return_value = "2"
        self.assertEqual(self.client.post("/emails/1/attachments/1").status_code, 404)
        for suffix in ("", "/1/download", "/1/text"):
            self.assertEqual(self.client.get("/emails/1/attachments" + suffix + "?source=local").status_code, 404)
        self.client.cookies.clear()
        self.assertEqual(self.client.post("/emails/1/attachments/1").status_code, 401)
        download.assert_not_called()

    @patch("app.routers.emails.fetch_message_body")
    def test_chunk_preview_reads_only_saved_text(self, fetch):
        path = "/emails/2/chunks"
        self.assertEqual(self.client.get(path).status_code, 404)
        fetch.assert_not_called()
        fetch.return_value = "Meeting at noon."
        self.assertEqual(self.client.post("/emails/2/body").status_code, 204)
        fetch.reset_mock()
        result = self.client.get(path)
        self.assertEqual(result.json(), [{
            "email_id": 2, "part_id": None, "page": None, "start": 0,
            "end": 16, "text": "Meeting at noon.",
        }])
        self.assertIn("no-store", result.headers["cache-control"])
        self.assertEqual(self.client.get("/emails/4/chunks").status_code, 404)
        self.client.cookies.clear()
        self.assertEqual(self.client.get(path).status_code, 401)
        fetch.assert_not_called()

    @patch("app.routers.emails.download_attachment")
    def test_pdf_chunks_keep_page_and_part_ids(self, download):
        from app.schemas.email_message import PdfPage

        path = "/emails/2/chunks?part_id=1.2"
        self.assertEqual(self.client.get(path).status_code, 404)
        pdf = AttachmentInfo(part_id="1.2", filename="a.pdf",
                             mime_type="application/pdf", size_bytes=5)
        download.return_value = (pdf, b"%PDF-")
        pages = [PdfPage(page=i, text=t) for i, t in enumerate(["One", "", "Three"], 1)]
        with patch("app.routers.emails.extract_pdf_pages", return_value=pages):
            self.assertEqual(self.client.post("/emails/2/attachments/1.2").status_code, 204)
        download.reset_mock()
        result = self.client.get(path)
        self.assertEqual([(x["part_id"], x["page"], x["text"]) for x in result.json()],
                         [("1.2", 1, "One"), ("1.2", 3, "Three")])
        with patch("app.routers.emails.embed", return_value=[0.0] * 384) as encode:
            preview = self.client.get("/emails/2/embeddings?part_id=1.2&offset=1")
            chunk, = preview.json()
            self.assertEqual((chunk["part_id"], chunk["page"]), ("1.2", 3))
            encode.assert_called_once_with("Three")
        self.login.return_value = "2"
        self.assertEqual(self.client.get(path).status_code, 404)
        download.assert_not_called()

    @patch("app.routers.emails.embed")
    @patch("app.routers.emails.fetch_message_body")
    def test_local_embedding_preview(self, fetch, encode):
        path = "/emails/2/embeddings"
        self.assertEqual(self.client.get(path).status_code, 404)
        self.assertEqual(self.client.get(path + "?part_id=bad").status_code, 404)
        self.assertEqual(self.client.get(path + "?limit=9").status_code, 422)
        self.assertEqual(self.client.get(path + "?offset=-1").status_code, 422)
        encode.assert_not_called()
        fetch.return_value = "a" * 1000 + "tail"
        self.assertEqual(self.client.post("/emails/2/body").status_code, 204)
        fetch.reset_mock()
        encode.return_value = [1.0] + [0.0] * 383
        result = self.client.get(path + "?offset=1")
        self.assertEqual(result.status_code, 200)
        self.assertIn("no-store", result.headers["cache-control"])
        chunk, = result.json()
        self.assertEqual(chunk["text"], "tail")
        self.assertEqual(chunk["start"], 1000)
        self.assertEqual(len(chunk["embedding"]), 384)
        self.assertEqual(self.client.get(path + "?offset=2").json(), [])
        self.login.return_value = "2"
        self.assertEqual(self.client.get(path).status_code, 404)
        self.client.cookies.clear()
        self.assertEqual(self.client.get(path).status_code, 401)
        encode.assert_called_once_with("tail")
        fetch.assert_not_called()

    @patch("app.services.vector_storage.embed")
    @patch("app.routers.emails.fetch_message_body")
    def test_index_and_reuse_body_vectors(self, fetch, encode):
        fetch.return_value = "a" * 1000 + "tail"
        encode.return_value = [1.0] + [0.0] * 383
        self.client.post("/emails/2/body")
        path = "/emails/2/embeddings"
        local = path + "?source=local"
        self.assertEqual(self.client.get(local).status_code, 404)
        self.assertEqual(self.client.post(path).json()["count"], 2)
        self.assertEqual(encode.call_count, 2)
        encode.reset_mock()
        self.assertEqual(self.client.post(path).json()["count"], 2)
        result = self.client.get(local + "&offset=1")
        self.assertIn("no-store", result.headers["cache-control"])
        self.assertEqual(result.json()[0]["text"], "tail")
        self.assertEqual(result.json()[0]["embedding"], encode.return_value)
        self.login.return_value = "2"
        self.assertEqual(self.client.post(path).status_code, 404)
        self.assertEqual(self.client.get(local).status_code, 404)
        self.login.return_value = "1"
        fetch.return_value = "b" * 1000 + "test"
        self.client.post("/emails/2/body")
        self.assertEqual(self.client.get(local).status_code, 404)
        encode.assert_not_called()
        self.client.cookies.clear()
        self.assertEqual(self.client.post(path).status_code, 401)

    @patch("app.services.vector_storage.embed")
    @patch("app.routers.emails.download_attachment")
    def test_pdf_vectors_keep_page_and_expire_on_refresh(self, download, encode):
        from tests.test_pdf_text import sample_pdf

        data = sample_pdf()
        info = AttachmentInfo(part_id="1", filename="sample.pdf",
                              mime_type="application/pdf", size_bytes=len(data))
        download.return_value = info, data
        self.assertEqual(self.client.post("/emails/2/attachments/1").status_code, 204)
        path = "/emails/2/embeddings?part_id=1"
        encode.return_value = [0.5] * 384
        self.assertEqual(self.client.post(path).json()["count"], 1)
        row, = self.client.get(path + "&source=local").json()
        self.assertEqual((row["page"], row["part_id"]), (1, "1"))
        self.assertEqual(self.client.get("/emails/2/embeddings?source=local").status_code, 404)
        self.client.post("/emails/2/attachments/1")
        self.assertEqual(self.client.get(path + "&source=local").status_code, 404)

    @patch("app.services.vector_storage.embed")
    @patch("app.routers.emails.fetch_message_body")
    def test_failed_index_has_no_partial_results(self, fetch, encode):
        fetch.return_value = "a" * 1200
        self.client.post("/emails/2/body")
        encode.side_effect = [[1.0] * 384, HTTPException(503, "Unavailable")]
        path = "/emails/2/embeddings"
        self.assertEqual(self.client.post(path).status_code, 503)
        self.assertEqual(self.client.get(path + "?source=local").status_code, 404)

    @patch("app.services.vector_storage.embed")
    @patch("app.routers.emails.fetch_message_body")
    def test_index_does_not_save_vectors_if_text_changes(self, fetch, encode):
        fetch.return_value = "old"
        self.client.post("/emails/2/body")

        def change_source(text):
            fetch.return_value = "new"
            self.assertEqual(self.client.post("/emails/2/body").status_code, 204)
            return [0.5] * 384

        encode.side_effect = change_source
        self.assertEqual(self.client.post("/emails/2/embeddings").status_code, 409)
        self.assertEqual(self.client.get("/emails/2/embeddings?source=local").status_code, 404)

    @patch("app.routers.emails.search_passages")
    def test_search_request_requires_login_and_valid_input(self, search):
        for params in [{}, {"question": "  "}, {"question": "x" * 1001},
                       {"question": "test", "limit": 21}, {"question": "test", "limit": 0},
                       {"question": "test", "account_id": 0}, {"question": "test", "user_id": 2}]:
            self.assertEqual(self.client.post("/emails/search", json=params).status_code, 422)
        self.client.cookies.clear()
        self.assertEqual(self.client.post("/emails/search", json={"question": "test"}).status_code, 401)
        search.assert_not_called()

    @patch("app.routers.emails.search_passages", return_value=[])
    def test_semantic_search_empty_index(self, search):
        result = self.client.post("/emails/search", json={"question": "  electricity  "})
        self.assertEqual(result.json(), [])
        self.assertIn("no-store", result.headers["cache-control"])
        _, user_id, request = search.call_args.args
        self.assertEqual(user_id, 1)
        self.assertEqual(request.question, "electricity")
        self.assertEqual(request.limit, 5)

    @patch("app.routers.chat.search_passages", return_value=[])
    def test_chat_checks_account_and_session(self, search):
        data = {"question": " Total? ", "account_id": 2}
        result = self.client.post("/chat", json=data)
        self.assertEqual(result.status_code, 200)
        self.assertIn("no-store", result.headers["cache-control"])
        self.assertEqual(result.json()["sources"], [])
        _, uid, request = search.call_args.args
        self.assertEqual((uid, request.question, request.account_id, request.limit), (1, "Total?", 2, 3))
        for invalid in [{"question": "  "}, {"question": 5}, {**data, "user_id": 2}]:
            self.assertEqual(self.client.post("/chat", json=invalid).status_code, 422)
        self.client.cookies.clear()
        self.assertEqual(self.client.post("/chat", json=data).status_code, 401)
        self.assertEqual(search.call_count, 1)

    @patch("app.routers.chat.search_passages", return_value=[])
    @patch("app.routers.chat.generate_answer")
    def test_chat_saves_and_continues_only_the_requested_conversation(self, generate, search):
        citation = Citation(email_id=1, subject="Meeting", part_id=None, filename=None,
                            page=None, quote="Room 3")
        generate.return_value = ChatResponse(answer="Room 3", sources=[citation])
        first = self.client.post("/chat", json={"question": "Where?"})
        self.assertEqual(first.status_code, 200)
        chat_id = first.json()["conversation_id"]
        second = self.client.post("/chat", json={"question": "Which room?", "conversation_id": chat_id})
        self.assertEqual(second.json()["conversation_id"], chat_id)
        third = self.client.post("/chat", json={"question": "New chat?"})
        self.assertNotEqual(third.json()["conversation_id"], chat_id)
        chat = self.db.get(Conversation, chat_id)
        self.assertEqual(chat.user_id, 1)
        self.assertEqual([m.content for m in chat.messages],
                         ["Where?", "Room 3", "Which room?", "Room 3"])
        self.assertEqual(chat.messages[1].sources, first.json()["sources"])

    @patch("app.routers.chat.search_passages", return_value=[])
    @patch("app.routers.chat.generate_answer")
    def test_invalid_or_foreign_chat_is_rejected_before_search(self, generate, search):
        other = Conversation(user_id=2, title="Private")
        self.db.add(other)
        self.db.commit()
        for chat_id, code in [(other.id, 404), (9999, 404), (0, 422), (True, 422)]:
            response = self.client.post("/chat", json={"question": "Hi", "conversation_id": chat_id})
            self.assertEqual(response.status_code, code)
        search.assert_not_called()
        generate.assert_not_called()

    @patch("app.routers.chat.search_passages", return_value=[])
    @patch("app.routers.chat.generate_answer", side_effect=HTTPException(503, "Unavailable"))
    def test_provider_failure_does_not_start_a_conversation(self, generate, search):
        self.assertEqual(self.client.post("/chat", json={"question": "Hello"}).status_code, 503)
        self.assertEqual(self.db.query(Conversation).count(), 0)
