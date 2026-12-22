"""Fail-closed policy for temporarily disabled PDF capabilities."""

from __future__ import annotations

PDF_CAPABILITY_DISABLED_MESSAGE = (
    "PDF upload, extraction, and memory ingestion are temporarily disabled "
    "because the configured PDF dependency has an unresolved security advisory."
)


class PDFCapabilityDisabledError(RuntimeError):
    """Raised whenever a quarantined PDF capability is requested."""


def reject_pdf_processing() -> None:
    """Reject PDF processing without importing or invoking a parser."""
    raise PDFCapabilityDisabledError(PDF_CAPABILITY_DISABLED_MESSAGE)
