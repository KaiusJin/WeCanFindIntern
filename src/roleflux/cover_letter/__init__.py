"""Cover letter generation and export module."""

from roleflux.cover_letter.export import export_docx, export_pdf
from roleflux.cover_letter.models import (
    CoverLetterContact,
    CoverLetterExportRequest,
    CoverLetterRequest,
    CoverLetterResponse,
)
from roleflux.cover_letter.service import generate_cover_letter

__all__ = [
    "CoverLetterContact",
    "CoverLetterExportRequest",
    "CoverLetterRequest",
    "CoverLetterResponse",
    "export_docx",
    "export_pdf",
    "generate_cover_letter",
]
