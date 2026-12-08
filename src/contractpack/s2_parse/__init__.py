"""S2 parsers: DOCX, PDF, plain/HTML/RTF, OCR."""

from contractpack.s2_parse.dispatch import parse_document
from contractpack.s2_parse.docx import parse_docx
from contractpack.s2_parse.pdf_text import parse_pdf_text

__all__ = ["parse_document", "parse_docx", "parse_pdf_text"]
