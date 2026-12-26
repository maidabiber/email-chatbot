from functools import lru_cache
from pathlib import Path
from threading import Lock

import numpy as np
from fastapi import HTTPException
from onnxruntime import InferenceSession, SessionOptions
from tokenizers import Tokenizer

MODEL_DIR = Path(__file__).resolve().parents[2] / ".models" / "multilingual-e5-small"
MODEL_ID = "Xenova/multilingual-e5-small:761b726d:quantized"
DIMENSIONS = 384
MAX_TOKENS = 512
_model_lock = Lock()


@lru_cache(maxsize=1)
def load_model():
    options = SessionOptions()
    options.intra_op_num_threads = 2
    try:
        tokenizer = Tokenizer.from_file(str(MODEL_DIR / "tokenizer.json"))
        tokenizer.no_padding()
        tokenizer.no_truncation()
        session = InferenceSession(
            str(MODEL_DIR / "model_quantized.onnx"), sess_options=options,
            providers=["CPUExecutionProvider"],
        )
    except Exception as exc:
        raise HTTPException(503, "Local model unavailable. Run scripts/download_embeddings.py.") from exc
    return tokenizer, session


def embed(text: str, *, query: bool = False) -> list[float]:
    """Return a unit vector for a question or a saved passage, entirely offline."""
    if not text.strip():
        raise ValueError("Cannot embed blank text.")
    with _model_lock:
        tokenizer, session = load_model()

    prefix = tokenizer.encode("query:" if query else "passage:", add_special_tokens=False).ids
    tokens = tokenizer.encode(text, add_special_tokens=False).ids
    # XLM-R uses <s> and </s>. Split by token count to avoid dropping the tail.
    start = tokenizer.token_to_id("<s>")
    end = tokenizer.token_to_id("</s>")
    capacity = MAX_TOKENS - len(prefix) - 2
    total = np.zeros(DIMENSIONS, dtype=np.float64)
    for pos in range(0, len(tokens), capacity):
        window = tokens[pos:pos + capacity]
        ids = np.array([[start, *prefix, *window, end]], dtype=np.int64)
        inputs = {"input_ids": ids, "attention_mask": np.ones_like(ids)}
        if any(item.name == "token_type_ids" for item in session.get_inputs()):
            inputs["token_type_ids"] = np.zeros_like(ids)
        # Each window runs without padding, so every output token contributes.
        hidden = session.run(None, inputs)[0]
        total += hidden[0].mean(axis=0) * len(window)

    norm = np.linalg.norm(total)
    if not np.isfinite(norm) or norm == 0:
        raise HTTPException(422, "Could not encode this text.")
    return (total / norm).tolist()
