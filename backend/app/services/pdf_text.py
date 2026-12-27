import json
import subprocess
import sys
from pathlib import Path

from fastapi import HTTPException

from app.schemas.email_message import PdfPage

WORKER = Path(__file__).with_name("pdf_worker.py")


def extract_pdf_pages(content: bytes) -> list[PdfPage]:
    if not content.startswith(b"%PDF-"):
        raise HTTPException(415, "Only PDF attachments are supported.")
    try:
        result = subprocess.run(
            [sys.executable, "-I", str(WORKER)],
            input=content,
            stdout=subprocess.PIPE,
            stderr=subprocess.DEVNULL,
            timeout=15,
            check=True,
        )
        data = json.loads(result.stdout)
    except subprocess.TimeoutExpired:
        raise HTTPException(422, "PDF extraction timed out.") from None
    except (subprocess.CalledProcessError, ValueError):
        raise HTTPException(422, "Could not read this PDF.") from None

    if data.get("error") == "encrypted":
        raise HTTPException(422, "Encrypted PDFs are not supported.")
    if data.get("error") == "large":
        raise HTTPException(413, "PDF exceeds 100 pages or 500,000 characters.")
    return [PdfPage(**page) for page in data["pages"]]
