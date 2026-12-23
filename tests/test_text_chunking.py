from unittest import TestCase

from app.services.text_chunking import MAX_CHARS, OVERLAP, chunk_text


class ChunkTests(TestCase):
    def test_blank_and_exact_limit(self):
        self.assertEqual(list(chunk_text(" \n" * 2000, 1)), [])
        text = "a" * MAX_CHARS
        self.assertEqual([c.text for c in chunk_text(text, 1)], [text])

    def test_boundaries_and_overlap(self):
        for separator in ("\n\n", ". ", " "):
            paragraph = "word " * 150 + "end" + separator
            chunks = list(chunk_text(paragraph + "b" * 500, 2))
            self.assertEqual(chunks[0].text, paragraph.rstrip())
            self.assertTrue(0 < chunks[0].end - chunks[1].start <= OVERLAP)
            self.assertTrue(chunks[1].text.startswith("word "))

    def test_stable_offsets_and_coverage(self):
        for text in ("a" * 3001, "long \u010dlanak. " * 500, "word " * 501):
            chunks = list(chunk_text(text, 3))
            self.assertEqual(chunks, list(chunk_text(text, 3)))
            last = 0
            for chunk in chunks:
                self.assertEqual(chunk.text, text[chunk.start:chunk.end])
                self.assertLessEqual(len(chunk.text), MAX_CHARS)
                self.assertLessEqual(chunk.start, last)
                self.assertGreater(chunk.end, last)
                last = chunk.end
            self.assertEqual(last, len(text))

    def test_trailing_spaces_do_not_repeat_the_last_passage(self):
        text = "word " * 200 + " " * 2000
        self.assertEqual(len(list(chunk_text(text, 1))), 1)
