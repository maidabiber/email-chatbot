from types import SimpleNamespace
from unittest import TestCase, skipUnless
from unittest.mock import patch

import numpy as np

from app.services.embeddings import DIMENSIONS, MODEL_DIR, embed


class EmbeddingTests(TestCase):
    def test_blank_text(self):
        with self.assertRaises(ValueError):
            embed("  \n")

    @patch("app.services.embeddings.load_model")
    def test_long_text_keeps_tail_and_prefix(self, load):
        tokenizer, session = load.return_value = (load.tokenizer, load.session)
        tokenizer.encode.side_effect = lambda text, **kw: SimpleNamespace(
            ids=[7] if text == "query:" else [5] * 509 + [9]
        )
        tokenizer.token_to_id.side_effect = {"<s>": 0, "</s>": 2}.get
        session.get_inputs.return_value = []
        session.run.return_value = [np.ones((1, 1, DIMENSIONS))]
        result = embed("long question", query=True)
        self.assertEqual(session.run.call_count, 2)
        first, second = session.run.call_args_list
        self.assertEqual(first.args[1]["input_ids"].shape, (1, 512))
        self.assertEqual(second.args[1]["input_ids"].tolist(), [[0, 7, 9, 2]])
        self.assertAlmostEqual(np.linalg.norm(result), 1.0)


@skipUnless((MODEL_DIR / "model_quantized.onnx").is_file(), "Download local model first")
class LocalModelTests(TestCase):
    def test_bosnian_question_ranks_bill_above_meeting(self):
        question = embed("Koliki je ra\u010dun za struju?", query=True)
        bill = embed("Faktura za elektri\u010dnu energiju iznosi 75 KM.")
        meeting = embed("Sastanak projektnog tima je sutra u deset sati.")
        self.assertEqual(len(bill), 384)
        self.assertAlmostEqual(np.linalg.norm(bill), 1.0)
        self.assertGreater(np.dot(question, bill), np.dot(question, meeting))
