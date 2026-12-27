from datetime import datetime, timezone
from unittest import TestCase

from sqlalchemy import create_engine, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.database import Base
from app.models import EmailAccount, EmailMessage, User
from app.schemas.gmail import GmailMessage
from app.services.email_storage import save_messages


class EmailStorageTests(TestCase):
    def setUp(self):
        engine = create_engine("sqlite://")
        self.addCleanup(engine.dispose)
        with engine.connect() as conn:
            conn.exec_driver_sql("PRAGMA foreign_keys=ON")
        Base.metadata.create_all(engine)
        self.db = self.enterContext(Session(engine))
        user = User(name="Alice", email="alice@example.com")
        for account_id in (1, 2):
            self.db.add(EmailAccount(
                id=account_id, user=user, provider="gmail",
                email_address=f"alice{account_id}@example.com",
            ))
        self.db.commit()
        self.message = GmailMessage(
            id="m1", subject="Hello", sender="sender@example.com",
            date=datetime(2026, 1, 1, tzinfo=timezone.utc), snippet="Preview",
        )

    def test_repeated_import_preserves_existing_message(self):
        first = self.message
        self.assertEqual(save_messages(self.db, 1, [first, first]), 1)
        changed = first.model_copy(update={"subject": "Changed"})
        second = first.model_copy(update={"id": "m2"})
        self.assertEqual(save_messages(self.db, 1, [changed, second]), 1)
        self.assertEqual(save_messages(self.db, 1, [first, second]), 0)
        rows = self.db.scalars(select(EmailMessage).order_by(EmailMessage.id)).all()
        self.assertEqual([row.gmail_message_id for row in rows], ["m1", "m2"])
        self.assertEqual(rows[0].subject, "Hello")
        self.assertEqual(rows[0].sender, first.sender)
        self.assertEqual(rows[0].snippet, first.snippet)

    def test_same_message_id_in_two_accounts(self):
        for account_id in (1, 2):
            self.assertEqual(save_messages(self.db, account_id, [self.message]), 1)

    def test_empty_import(self):
        self.assertEqual(save_messages(self.db, 1, []), 0)
        self.assertIsNone(self.db.scalar(select(EmailMessage)))

    def test_invalid_account_rolls_back_and_session_remains_usable(self):
        with self.assertRaises(IntegrityError):
            save_messages(self.db, 999, [self.message])
        self.assertEqual(save_messages(self.db, 1, [self.message]), 1)
