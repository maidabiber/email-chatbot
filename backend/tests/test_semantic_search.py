"""Opt-in PostgreSQL test. Run with RUN_PGVECTOR_TESTS=1 on a migrated local DB."""
import os
from datetime import datetime, timezone
from unittest import TestCase, skipUnless
from unittest.mock import patch

from fastapi.testclient import TestClient
from sqlalchemy.orm import Session

from app.database import engine, get_db
from app.main import app
from app.models import ChunkVector, EmailAccount, EmailAttachment, EmailMessage, User
from app.services import oauth_session_service
from app.services.embeddings import MODEL_ID


@skipUnless(os.getenv("RUN_PGVECTOR_TESTS") == "1", "Requires local pgvector")
class SemanticSearchTests(TestCase):
    def setUp(self):
        self.enterContext(patch.dict("os.environ", LLM_PROVIDER="ollama"))
        self.addCleanup(engine.dispose)
        conn = self.enterContext(engine.connect())
        transaction = conn.begin()
        self.addCleanup(transaction.rollback)
        db = self.enterContext(Session(conn, join_transaction_mode="create_savepoint"))
        self.db = db
        app.dependency_overrides[get_db] = lambda: db
        self.addCleanup(app.dependency_overrides.pop, get_db)
        self.client = self.enterContext(TestClient(app))
        self.client.cookies.set("app_session", "test")
        self.enterContext(patch.object(oauth_session_service.client, "get", return_value="-901"))
        for uid in (-901, -902):
            db.add(User(id=uid, name="Test", google_sub=str(uid), email=f"{uid}@example.invalid"))
        db.flush()
        for aid, uid in [(2000000001, -901), (2000000002, -901), (2000000003, -902)]:
            db.add(EmailAccount(id=aid, user_id=uid, provider="gmail",
                                email_address=f"{aid}@example.invalid"))
        db.flush()
        for mid in (-1, -2, -3):
            db.add(EmailMessage(id=mid, email_account_id=2000000000 - mid, gmail_message_id=str(mid),
                                received_at=datetime.now(timezone.utc), subject=f"Test {mid}",
                                sender="test@example.invalid", snippet="", body="Hello team"))
        db.flush()
        db.add(EmailAttachment(
            email_id=-2, part_id="1.2", filename="bill.pdf", mime_type="application/pdf",
            content=b"sample", size_bytes=6,
            pages=[{"page": 1, "text": ""}, {"page": 2, "text": "ID: \u010drveni!"}],
        ))
        # Both the foreign message and the obsolete model would rank first.
        for mid, part, model, vector in [
            (-3, "", MODEL_ID, [1, 0]), (-2, "", "old-model", [1, 0]),
            (-1, "", MODEL_ID, [0, 1]), (-2, "1.2", MODEL_ID, [0.8, 0.6]),
        ]:
            db.add(ChunkVector(
                email_id=mid, source_key=part, model=model, chunk_index=0,
                page=2 if part else None, start_offset=4 if part else 0, end_offset=10,
                embedding=vector + [0] * 382,
            ))
        db.commit()

    @patch("app.services.semantic_search.embed", return_value=[1.0] + [0.0] * 383)
    @patch("app.services.chat_service.ask_ollama")
    def test_follow_up_retrieves_previous_source_without_replaying_chat(self, ask, encode):
        from app.services.chat_service import Draft
        from app.schemas.chat import ChatResponse, Citation
        from app.services.conversation_service import save_turn

        self.db.get(EmailMessage, -1).subject = "Workshop - remote"
        self.db.get(EmailMessage, -2).subject = "Invoice due Friday"
        self.db.commit()
        first = "Where is the workshop?"
        reply = ChatResponse(answer="Private draft", sources=[Citation(
            email_id=-1, subject="Workshop - remote", quote="Workshop",
            part_id=None, filename=None, page=None,
        )])
        cid = save_turn(self.db, user_id=-901, question=first, response=reply)

        def send(question):
            response = self.client.post("/chat", json={
                "question": question, "conversation_id": cid,
            })
            self.assertEqual(response.status_code, 200, response.text)
            return response.json()

        # The standalone embedding misses the workshop. Only the contextual
        # search ranks it highly, and a different account also has results.
        encode.side_effect = lambda text, query: (
            [0.0, 1.0] if first in text else [1.0, 0.0]
        ) + [0.0] * 382
        ask.return_value = Draft(answer="Yes", quote="remote")
        result = send("Is it remote?")
        self.assertEqual(result["sources"][0]["email_id"], -1)
        self.assertEqual(ask.call_args.args[0], "Is it remote?")
        self.assertIn("Recent source", ask.call_args.args[1][0])
        self.assertNotIn(first, str(ask.call_args))
        self.assertNotIn("Private draft", str(ask.call_args))
        ask.return_value = Draft(answer="Friday", quote="Invoice due Friday")
        result = send("When is the Invoice due?")
        self.assertEqual(result["sources"][0]["email_id"], -2)
        self.assertNotIn("Workshop", str(ask.call_args))
        self.assertNotIn("Recent source", str(ask.call_args))

    @patch("app.services.semantic_search.embed", return_value=[1.0] + [0.0] * 383)
    def test_rank_owned_passages(self, encode):
        def search(**params):
            response = self.client.post("/emails/search", json={"question": "  bill  ", **params})
            self.assertEqual(response.status_code, 200, response.text)
            self.assertIn("no-store", response.headers["cache-control"])
            return response.json()

        pdf, email = search()
        encode.assert_called_once_with("bill", query=True)
        self.assertAlmostEqual(pdf["score"], 0.8, places=5)
        self.assertEqual((pdf["email_id"], pdf["part_id"], pdf["filename"], pdf["page"]),
                         (-2, "1.2", "bill.pdf", 2))
        self.assertEqual(pdf["text"], "\u010drveni")
        self.assertEqual(email["text"], "Hello team")
        self.assertIsNone(email["part_id"])
        self.assertEqual(search(limit=1), [pdf])
        self.assertEqual(search(account_id=2000000001), [email])
        self.assertEqual(search(account_id=2000000003), [])

    @patch("app.services.semantic_search.embed", return_value=[1.0] + [0.0] * 383)
    @patch("app.services.chat_service.ask_ollama")
    def test_subject_and_body_answers_use_the_same_model_and_respect_scope(self, ask, encode):
        from app.services.chat_service import Draft

        message = self.db.get(EmailMessage, -1)
        subject = "Example Labs is hiring an AI Engineer"
        message.subject = subject
        self.db.get(ChunkVector, (-1, "", 0)).embedding = [1.0] + [0.0] * 383
        self.db.commit()

        def chat(question, account=2000000001):
            response = self.client.post("/chat", json={
                "question": question, "account_id": account,
            })
            self.assertEqual(response.status_code, 200, response.text)
            return response.json()

        ask.return_value = Draft(quote="AI Engineer", answer="AI Engineer")
        result = chat("What position is Example Labs hiring for?")
        self.assertEqual(result["sources"][0]["quote"], "AI Engineer")
        self.assertIn(subject, ask.call_args.args[1][0])
        self.assertEqual(chat("What position is Another hiring for?")["sources"], [])
        self.assertEqual(chat("What did Example Labs say?", 2000000002)["sources"], [])
        self.assertEqual(chat("What did Example Labs say?", 2000000003)["sources"], [])
        ask.assert_called_once()
        message = self.db.get(EmailMessage, -1)
        message.subject = "Project deadline"
        message.body = "Due Friday"
        self.db.commit()
        ask.return_value = Draft(quote="Due Friday", answer="Friday")
        result = chat("When is the project due?")
        self.assertEqual(result["answer"], "Friday")
        self.assertEqual(ask.call_count, 2)

    @patch("app.services.semantic_search.embed", return_value=[1.0] + [0.0] * 383)
    def test_subject_breaks_close_matches_without_changing_score(self, encode):
        self.db.get(EmailMessage, -1).subject = "Flight confirmation"
        self.db.get(ChunkVector, (-1, "", 0)).embedding = [0.79, 0.61] + [0] * 382
        self.db.commit()
        hit = self.client.post("/emails/search", json={"question": "Flight?", "limit": 1}).json()[0]
        self.assertEqual(hit["email_id"], -1)
        self.assertLess(hit["score"], 0.8)

    def test_local_model_finds_bill_on_second_pdf_page(self):
        from app.services.embeddings import MODEL_DIR, embed

        if not (MODEL_DIR / "model_quantized.onnx").is_file():
            self.skipTest("Requires the local E5 model")
        db = self.db
        bill = "Faktura za elektri\u010dnu energiju iznosi 75 KM."
        meeting = "Sastanak projektnog tima je sutra u deset sati."
        db.get(EmailMessage, -1).body = meeting
        db.get(EmailAttachment, (-2, "1.2")).pages = [
            {"page": 1, "text": ""}, {"page": 2, "text": bill},
        ]
        for mid, part, text in [(-1, "", meeting), (-2, "1.2", bill)]:
            row = db.get(ChunkVector, (mid, part, 0))
            row.start_offset, row.end_offset = 0, len(text)
            row.embedding = embed(text)
        db.commit()
        result = self.client.post("/emails/search", json={"question": "Koliki je ra\u010dun za struju?"})
        self.assertEqual(result.status_code, 200, result.text)
        first, second = result.json()
        self.assertEqual((first["filename"], first["page"], first["text"]), ("bill.pdf", 2, bill))
        self.assertEqual(second["text"], meeting)
        self.assertGreater(first["score"], second["score"])

        if os.getenv("RUN_OLLAMA_TESTS") == "1":
            answer = self.client.post("/chat", json={"question": "Koliki je ra\u010dun za struju?"})
            self.assertEqual(answer.status_code, 200, answer.text)
            self.assertIn("75", answer.json()["answer"])
            citation, = answer.json()["sources"]
            self.assertEqual((citation["filename"], citation["page"]), ("bill.pdf", 2))
            self.assertIn(citation["quote"], bill)
            unknown = self.client.post("/chat", json={"question": "What is the flight number?"})
            self.assertEqual(unknown.json()["sources"], [])
