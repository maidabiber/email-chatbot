from unittest import TestCase
from unittest.mock import patch

import requests
from fastapi import HTTPException

from app.schemas.search import SearchHit
from app.services.chat_service import Draft, NO_ANSWER, ask_ollama, generate_answer


def hit(score=0.85):
    return SearchHit(
        email_id=7, subject="Electricity", part_id="1", filename="bill.pdf",
        page=2, start=0, end=12, text="Total 75 KM.", score=score,
    )


class ChatTests(TestCase):
    def setUp(self):
        self.enterContext(patch.dict("os.environ", LLM_PROVIDER="ollama"))

    @patch("app.services.chat_service.ask_ollama")
    def test_empty_or_weak_passages_skip_generation(self, ask):
        for results in ([], [hit(0.77)]):
            result = generate_answer("Flight?", results)
            self.assertEqual(result.answer, NO_ANSWER)
            self.assertEqual(result.sources, [])
        ask.assert_not_called()

    @patch("app.services.chat_service.ask_ollama")
    def test_only_matching_passage_is_cited(self, ask):
        ask.return_value = Draft(quote="Total 75 KM.", answer="75 KM")
        answer = generate_answer("Total?", [hit(), hit(0.77)])
        ask.assert_called_once_with("Total?", ["Subject: Electricity\nText: Total 75 KM."])
        self.assertEqual(answer.answer, "75 KM")
        self.assertEqual(answer.sources[0].filename, "bill.pdf")
        self.assertEqual(answer.sources[0].page, 2)

    @patch("app.services.chat_service.ask_ollama")
    def test_short_sentence_with_comma_is_not_replaced_by_a_quote(self, ask):
        source = hit().model_copy(update={"subject": "Workshop - online only"})
        ask.return_value = Draft(answer="Yes, it is online.", quote=source.subject)
        result = generate_answer("Is it online?", [], recent_hits=[source])
        self.assertEqual(result.answer, "Yes, it is online.")
        self.assertEqual(result.sources[0].quote, source.subject)

    @patch("app.services.chat_service.ask_ollama")
    def test_two_single_items_still_require_evidence(self, ask):
        ask.return_value = Draft(answer="Electricity, water", quote="Electricity")
        result = generate_answer("Which utilities?", [hit()])
        self.assertEqual(result.answer, "Electricity")

    @patch("app.services.chat_service.ask_ollama")
    def test_rejects_invented_quote_and_amount(self, ask):
        for quote, answer in [("Total 99 KM.", "99 KM"), ("Total 75 KM.", "99 KM"), ("", "")]:
            ask.return_value = Draft(quote=quote, answer=answer)
            self.assertEqual(generate_answer("Total?", [hit()]).answer, NO_ANSWER)

    @patch("app.services.chat_service.ask_ollama")
    def test_subject_quote_does_not_credit_the_pdf(self, ask):
        ask.return_value = Draft(quote="Electricity", answer="Electricity")
        citation, = generate_answer("Which utility?", [hit()]).sources
        self.assertIsNone(citation.filename)
        self.assertIsNone(citation.page)
        self.assertIsNone(citation.part_id)

    @patch("app.services.chat_service.ask_ollama")
    def test_cleaned_text_cannot_create_a_quote(self, ask):
        passage = hit().model_copy(update={"text": "Total https://example.org 75 KM."})
        ask.return_value = Draft(quote="Total  75 KM.", answer="75 KM")
        self.assertEqual(generate_answer("Total?", [passage]).sources, [])
        self.assertNotIn("https://", ask.call_args.args[1][0])

    @patch("app.services.chat_service.ask_ollama")
    def test_quote_preserves_original_whitespace(self, ask):
        original = "Total\r\n  75\tKM."
        passage = hit().model_copy(update={"text": original})
        ask.return_value = Draft(quote="Total 75 KM.", answer="75 KM")
        citation, = generate_answer("Total?", [passage]).sources
        self.assertEqual(citation.quote, original)
        ask.return_value = Draft(quote="Total 75KM.", answer="75 KM")
        self.assertEqual(generate_answer("Total?", [passage]).sources, [])

    @patch("app.services.chat_service.ask_ollama")
    def test_repeated_subject_is_ranked_once_across_chunks(self, ask):
        subject = "Workshop registration deadline moved to June"
        hits = [hit().model_copy(update={"subject": subject, "text": str(i)}) for i in range(4)]
        ask.return_value = Draft(quote=subject, answer="June")
        result = generate_answer("When is the workshop registration deadline?", hits)
        self.assertEqual(ask.call_args.args[1], [subject, "0", "1"])
        self.assertEqual(result.sources[0].quote, subject)

    @patch("requests.Session.post")
    def test_local_errors(self, post):
        for error, status in [(requests.Timeout(), 504), (requests.ConnectionError(), 503)]:
            post.side_effect = error
            with self.assertRaises(HTTPException) as exc:
                ask_ollama("Total?", ["Total 75 KM."])
            self.assertEqual(exc.exception.status_code, status)
        post.side_effect = None
        post.return_value.status_code = 200
        post.return_value.json.return_value = {"message": {"content": "invalid"}}
        with self.assertRaises(HTTPException) as exc:
            ask_ollama("Total?", ["Total 75 KM."])
        self.assertEqual(exc.exception.status_code, 502)
        self.assertFalse(post.call_args.kwargs["allow_redirects"])
