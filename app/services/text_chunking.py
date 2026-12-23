"""Split one saved body or PDF page into exact slices of its original text."""
import re
from collections.abc import Iterator

from app.schemas.email_message import TextChunk

MAX_CHARS = 1000
OVERLAP = 120
BREAKS = (
    re.compile(r"\n[ \t\r]*\n"),
    re.compile(r"(?<=[.!?])\s"),
    re.compile(r"\s"),
)


def chunk_text(text: str, email_id: int, *, part_id: str | None = None,
               page: int | None = None) -> Iterator[TextChunk]:
    start = 0
    previous_end = 0
    while start < len(text):
        end = min(start + MAX_CHARS, len(text))
        if end < len(text) and not text[end].isspace():
            # Prefer a complete paragraph, then a sentence, then a word.
            for pattern in BREAKS:
                matches = list(pattern.finditer(text, start + MAX_CHARS // 2, end))
                if matches:
                    end = matches[-1].start()
                    break

        # Overlap alone must never create an extra chunk.
        if text[previous_end:end].strip():
            yield TextChunk(
                email_id=email_id, part_id=part_id, page=page,
                start=start, end=end, text=text[start:end],
            )
        previous_end = end
        if end == len(text):
            break

        # Repeat whole words where possible. A long unbroken token needs a hard cut.
        boundary = re.search(r"\s+", text[end - OVERLAP:end])
        start = end - OVERLAP + boundary.end() if boundary else end
