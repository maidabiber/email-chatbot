import os
from unittest import TestCase
from unittest.mock import patch

import requests
from fastapi import HTTPException

from app.services import chat_service as chat


class ProviderTests(TestCase):
    def setUp(self):
        self.enterContext(patch.dict(os.environ, GROQ_API_KEY="fake", LLM_PROVIDER="groq"))
        self.post = self.enterContext(patch("requests.Session.post"))
        self.response = self.post.return_value
        self.response.status_code = 200

    @patch.object(chat, "ask_ollama")
    def test_key_alone_keeps_queries_local(self, local):
        del os.environ["LLM_PROVIDER"]
        chat.request_draft("Question", ["Text"])
        local.assert_called_once_with("Question", ["Text"])
        self.post.assert_not_called()

    def test_invalid_config_never_sends_data(self):
        for provider in ("unknown", "groq"):
            with self.subTest(provider=provider):
                os.environ.update(LLM_PROVIDER=provider, GROQ_API_KEY="")
                with self.assertRaises(HTTPException) as exc:
                    chat.request_draft("Question", ["Text"])
                self.assertEqual(exc.exception.status_code, 503)
        self.post.assert_not_called()

    def test_groq_request_and_citation(self):
        hit = chat.SearchHit(email_id=7, subject="Bill", part_id=None, filename=None,
                             page=None, start=0, end=12, text="Total 75 KM.", score=0.9)
        for quote, count in [("Total 75 KM.", 1), ("Fee 75 KM.", 0)]:
            draft = chat.Draft(answer="75 KM", quote=quote)
            self.response.json.return_value = {"choices": [{"message": {"content": draft.model_dump_json()}}]}
            result = chat.generate_answer("Total?", [hit])
            self.assertEqual(len(result.sources), count)
        self.assertEqual(self.post.call_args.args[0], chat.GROQ_URL)
        options = self.post.call_args.kwargs
        self.assertFalse(options["allow_redirects"])
        self.assertEqual(options["headers"]["Authorization"], "Bearer fake")
        self.assertNotIn("fake", str(options["json"]))

    def test_provider_errors_do_not_expose_content(self):
        self.response.json.return_value = {"choices": []}
        for status, expected in [(200, 502), (401, 503), (429, 429), (500, 503)]:
            self.response.status_code = status
            with self.assertRaises(HTTPException) as exc:
                chat.request_draft("private", ["private"])
            self.assertEqual(exc.exception.status_code, expected)
            self.assertNotIn("private", exc.exception.detail)

    def test_timeout(self):
        self.post.side_effect = requests.Timeout()
        with self.assertRaises(HTTPException) as exc:
            chat.request_draft("Question", ["Text"])
        self.assertEqual(exc.exception.status_code, 504)
