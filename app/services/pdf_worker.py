"""Parse untrusted PDF bytes in a separate, time-limited process."""
import json
import sys
from io import BytesIO

from pypdf import PdfReader

MAX_PAGES = 100
MAX_CHARACTERS = 500_000


def extract(data: bytes) -> dict:
    reader = PdfReader(BytesIO(data))
    if reader.is_encrypted:
        return {"error": "encrypted"}
    if len(reader.pages) > MAX_PAGES:
        return {"error": "large"}
    pages = []
    total = 0
    for number, page in enumerate(reader.pages, start=1):
        text = (page.extract_text() or "").strip()
        total += len(text)
        if total > MAX_CHARACTERS:
            return {"error": "large"}
        pages.append({"page": number, "text": text})
    return {"pages": pages}


if __name__ == "__main__":
    print(json.dumps(extract(sys.stdin.buffer.read())))
