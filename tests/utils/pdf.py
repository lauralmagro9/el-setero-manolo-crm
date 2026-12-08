"""Helpers to read the PDFs the app generates."""

import io

from pypdf import PdfReader


def pdf_text(data: bytes) -> str:
    """Return the text of every page of a PDF, with its whitespace collapsed to single spaces."""
    return " ".join(" ".join(page.extract_text().split()) for page in PdfReader(io.BytesIO(data)).pages)
