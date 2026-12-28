from datetime import datetime, timezone
from unittest import TestCase

from fastapi import HTTPException
from sqlalchemy import create_engine, select, text
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.database import Base
from app.models import Conversation, Message, User
from app.schemas.chat import ChatResponse, Citation
from app.services.conversation_service import get_conversation, save_turn


class ConversationServiceTests(TestCase):
    def setUp(self):
        engine = create_engine("sqlite://")
        self.addCleanup(engine.dispose)
        Base.metadata.create_all(engine)
        self.db = self.enterContext(Session(engine))
        self.db.add_all([
            User(id=1, name="Alice", email="alice@example.invalid"),
            User(id=2, name="Bob", email="bob@example.invalid"),
        ])
        self.db.commit()
        self.reply = ChatResponse(answer="Room 12", sources=[Citation(
            email_id=7, subject="Workshop", part_id="1", filename="agenda.pdf",
            page=2, quote="Meet in Room 12.",
        )])

    def save(self, question="Where?", owner=1, chat_id=None):
        return save_turn(self.db, user_id=owner, question=question,
                         response=self.reply, conversation_id=chat_id)

    def test_new_chat_preserves_content_and_sources(self):
        question = "Where?\n  " + "a" * 210
        chat_id = self.save(question)
        chat = get_conversation(self.db, user_id=1, conversation_id=chat_id)
        self.assertEqual(chat.title, "Where? " + "a" * 193)
        first, second = chat.messages
        self.assertEqual((first.role, first.content, first.sources), ("user", question, []))
        self.assertEqual((second.role, second.content), ("assistant", self.reply.answer))
        self.assertEqual(second.sources, self.reply.model_dump()["sources"])

    def test_append_preserves_title_and_updates_activity(self):
        chat_id = self.save()
        chat = self.db.get(Conversation, chat_id)
        chat.updated_at = datetime(2000, 1, 1, tzinfo=timezone.utc)
        self.db.commit()
        self.assertEqual(self.save("Which room?", chat_id=chat_id), chat_id)
        self.assertEqual(chat.title, "Where?")
        self.assertGreater(chat.updated_at.year, 2000)
        self.assertEqual([m.content for m in chat.messages],
                         ["Where?", "Room 12", "Which room?", "Room 12"])

    def test_missing_and_foreign_conversations_are_indistinguishable(self):
        chat_id = self.save()
        for target in (chat_id, chat_id + 1):
            with self.assertRaises(HTTPException) as exc:
                self.save(owner=2, chat_id=target)
            self.assertEqual(exc.exception.status_code, 404)
            self.assertEqual(exc.exception.detail, "Conversation not found.")
        self.assertEqual(len(self.db.get(Conversation, chat_id).messages), 2)

    def test_deleted_user_cannot_start_or_continue_a_chat(self):
        chat_id = self.save()
        self.db.get(User, 1).deleted_at = datetime.now(timezone.utc)
        self.db.commit()
        for target in (None, chat_id):
            with self.assertRaises(HTTPException) as exc:
                self.save(chat_id=target)
            self.assertEqual(exc.exception.status_code, 404)

    def test_failed_answer_leaves_no_question_or_empty_conversation(self):
        self.db.execute(text("""
            CREATE TRIGGER reject_answer BEFORE INSERT ON messages
            WHEN NEW.role = 'assistant'
            BEGIN SELECT RAISE(ABORT, 'test failure'); END
        """))
        self.db.commit()
        with self.assertRaises(IntegrityError):
            self.save()
        self.assertIsNone(self.db.scalar(select(Conversation)))
        self.assertIsNone(self.db.scalar(select(Message)))
