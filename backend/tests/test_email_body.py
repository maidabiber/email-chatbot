from base64 import urlsafe_b64encode
from unittest import TestCase
from unittest.mock import patch

from fastapi import HTTPException

from app.services.email_body import fetch_message_body


def part(text, mime="text/plain"):
    data = urlsafe_b64encode(text.encode()).decode().rstrip("=")
    return {"mimeType": mime, "body": {"data": data}}


class EmailBodyTests(TestCase):
    def setUp(self):
        self.enterContext(patch("app.services.email_body.authorize_gmail"))
        self.fetch = self.enterContext(patch("app.services.email_body.fetch_json"))

    def read(self, payload):
        self.fetch.return_value = {"payload": payload}
        return fetch_message_body(b"token", "abc")

    def test_nested_alternatives_and_attachments(self):
        payload = {"mimeType": "multipart/mixed", "parts": [
            {"mimeType": "multipart/alternative", "parts": [
                part("<b>HTML copy</b>", "text/html"), part("Pozdrav, Maida \u0107"),
            ]},
            {"mimeType": "text/plain", "filename": "private.txt",
             "body": {"attachmentId": "private"}},
            {**part("hidden"), "headers": [
                {"name": "Content-Disposition", "value": "attachment"},
            ]},
            part("Signature"),
        ]}
        self.assertEqual(self.read(payload), "Pozdrav, Maida \u0107\nSignature")
        self.fetch.assert_called_once()

    def test_html_only(self):
        html = ("<head><title>Title</title></head><style>p{}</style>"
                "<p>One &amp; two<br>Three</p><script>ignored()</script>")
        self.assertEqual(self.read(part(html, "text/html")), "One & two\nThree")

    def test_separate_text_part_and_charset(self):
        payload = {"mimeType": "text/plain", "body": {"attachmentId": "big"},
                   "headers": [{"name": "Content-Type", "value": "text/plain; charset=iso-8859-1"}]}
        self.fetch.side_effect = [{"payload": payload}, {"data": "Y2Fm6Q=="}]
        self.assertEqual(fetch_message_body(b"token", "abc"), "caf\xe9")
        self.assertTrue(self.fetch.call_args.args[1].endswith("/abc/attachments/big"))

    def test_no_text(self):
        self.assertEqual(self.read({"mimeType": "image/png"}), "")
        self.assertEqual(self.read({"mimeType": "text/plain", "body": {"size": 0}}), "")

    def test_missing_or_invalid_message(self):
        for data, status in [({}, 404), ({"payload": {"mimeType": "text/plain",
                                                       "body": {"data": "!!"}}}, 502)]:
            self.fetch.return_value = data
            with self.assertRaises(HTTPException) as error:
                fetch_message_body(b"token", "abc")
            self.assertEqual(error.exception.status_code, status)
