from unittest import TestCase

from sqlalchemy import create_engine, text
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.database import Base
from app.models import Conversation, Message, MessageRole, User


class ConversationModelTests(TestCase):
    def setUp(self):
        engine = create_engine("sqlite://")
        self.addCleanup(engine.dispose)
        Base.metadata.create_all(engine)
        self.db = self.enterContext(Session(engine))
        self.db.execute(text("PRAGMA foreign_keys=ON"))
        user = User(name="Alice", email="alice@example.invalid")
        self.chat = Conversation(user=user, title="Workshop")
        self.db.add(self.chat)
        self.db.flush()

    def test_reload_messages_with_sources_in_order(self):
        sources = [{"email_id": 7, "subject": "Workshop", "quote": "Room 12"}]
        self.chat.messages.extend([
            Message(role=MessageRole.USER, content="Where is the workshop?"),
            Message(role=MessageRole.ASSISTANT, content="Room 12", sources=sources),
        ])
        self.db.commit()
        self.assertEqual(self.chat.user.conversations, [self.chat])
        question, answer = self.chat.messages
        self.assertEqual(question.role, "user")
        self.assertEqual(question.sources, [])
        self.assertEqual(answer.role, "assistant")
        self.assertEqual(answer.sources, sources)

    def test_database_rejects_unknown_role(self):
        with self.assertRaises(IntegrityError):
            self.db.execute(text(
                "INSERT INTO messages (conversation_id, role, content) "
                "VALUES (:id, 'invalid', 'text')"
            ), {"id": self.chat.id})

    def test_database_rejects_missing_conversation(self):
        self.db.add(Message(conversation_id=-1, role=MessageRole.USER, content="Hello"))
        with self.assertRaises(IntegrityError):
            self.db.flush()
