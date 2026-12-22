"""Regression tests for the fail-closed PDF capability quarantine."""

from __future__ import annotations

import pytest

from openjarvis.connectors._stubs import Attachment
from openjarvis.connectors.pipeline import IngestionPipeline
from openjarvis.connectors.store import KnowledgeStore
from openjarvis.server.upload_router import (
    _ALLOWED_EXTENSIONS,
    _extract_text_from_pdf,
)
from openjarvis.tools import pdf_policy


def test_pdf_upload_is_not_allowed() -> None:
    assert ".pdf" not in _ALLOWED_EXTENSIONS


def test_pdf_upload_parser_is_disabled() -> None:
    with pytest.raises(
        pdf_policy.PDFCapabilityDisabledError, match="temporarily disabled"
    ):
        _extract_text_from_pdf(b"%PDF-1.4")


def test_pdf_attachment_ingestion_is_disabled(tmp_path) -> None:
    pipeline = IngestionPipeline(KnowledgeStore(db_path=tmp_path / "store.db"))
    attachment = Attachment(
        filename="document.pdf",
        mime_type="application/pdf",
        size_bytes=8,
        content=b"%PDF-1.4",
    )

    with pytest.raises(
        pdf_policy.PDFCapabilityDisabledError, match="temporarily disabled"
    ):
        pipeline._extract_attachment_text(attachment)


def test_non_pdf_attachment_remains_available(tmp_path) -> None:
    pipeline = IngestionPipeline(KnowledgeStore(db_path=tmp_path / "store.db"))
    attachment = Attachment(
        filename="document.txt",
        mime_type="text/plain",
        size_bytes=5,
        content=b"hello",
    )

    assert pipeline._extract_attachment_text(attachment) == "hello"
