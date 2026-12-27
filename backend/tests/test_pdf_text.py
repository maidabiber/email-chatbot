from io import BytesIO
from unittest import TestCase

from fastapi import HTTPException
from pypdf import PdfWriter
from pypdf.generic import DecodedStreamObject, DictionaryObject, NameObject

from app.services.pdf_text import extract_pdf_pages


def sample_pdf(count=2, encrypted=False):
    writer = PdfWriter()
    for _ in range(count):
        writer.add_blank_page(width=300, height=200)
    font = DictionaryObject({
        NameObject("/Type"): NameObject("/Font"),
        NameObject("/Subtype"): NameObject("/Type1"),
        NameObject("/BaseFont"): NameObject("/Helvetica"),
    })
    writer.pages[0]["/Resources"][NameObject("/Font")] = DictionaryObject({
        NameObject("/F1"): font,
    })
    stream = DecodedStreamObject()
    stream.set_data(b"BT /F1 12 Tf 20 100 Td (Invoice 123) Tj ET")
    writer.pages[0][NameObject("/Contents")] = stream
    if encrypted:
        writer.encrypt("example")
    output = BytesIO()
    writer.write(output)
    return output.getvalue()


class PdfTextTests(TestCase):
    def test_keeps_page_numbers_and_empty_pages(self):
        pages = extract_pdf_pages(sample_pdf())
        self.assertEqual([(p.page, p.text) for p in pages], [(1, "Invoice 123"), (2, "")])

    def test_unsupported_files(self):
        for content, status in [(b"hello", 415), (b"%PDF-broken", 422),
                                (sample_pdf(encrypted=True), 422), (sample_pdf(101), 413)]:
            with self.subTest(status=status):
                with self.assertRaises(HTTPException) as error:
                    extract_pdf_pages(content)
                self.assertEqual(error.exception.status_code, status)
