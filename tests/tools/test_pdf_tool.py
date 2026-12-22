"""Tests for the pdf_extract tool."""

from __future__ import annotations

import sys
from unittest.mock import MagicMock

from openjarvis.tools.pdf_tool import PDFExtractTool, _parse_pages


class TestPDFExtractTool:
    def test_spec(self):
        tool = PDFExtractTool()
        assert tool.spec.name == "pdf_extract"
        assert tool.spec.category == "media"
        assert "file_path" in tool.spec.parameters["properties"]
        assert "file_path" in tool.spec.parameters["required"]
        assert tool.spec.required_capabilities == ["file:read"]

    def test_tool_id(self):
        tool = PDFExtractTool()
        assert tool.tool_id == "pdf_extract"

    def test_no_file_path(self):
        tool = PDFExtractTool()
        result = tool.execute(file_path="")
        assert result.success is False
        assert "No file_path" in result.content

    def test_no_file_path_param(self):
        tool = PDFExtractTool()
        result = tool.execute()
        assert result.success is False
        assert "No file_path" in result.content

    def test_pdf_is_disabled_before_file_access(self):
        tool = PDFExtractTool()
        result = tool.execute(file_path="/nonexistent/doc.pdf")
        assert result.success is False
        assert "temporarily disabled" in result.content

    def test_not_a_pdf(self, tmp_path):
        f = tmp_path / "document.txt"
        f.write_text("not a pdf", encoding="utf-8")
        tool = PDFExtractTool()
        result = tool.execute(file_path=str(f))
        assert result.success is False
        assert "Not a PDF" in result.content

    def test_pdf_is_disabled_without_importing_parser(self, tmp_path, monkeypatch):
        f = tmp_path / "doc.pdf"
        f.write_bytes(b"%PDF-1.4 fake pdf content")
        parser = MagicMock()
        monkeypatch.setitem(sys.modules, "pdfplumber", parser)

        tool = PDFExtractTool()
        result = tool.execute(file_path=str(f))
        assert result.success is False
        assert "temporarily disabled" in result.content
        parser.open.assert_not_called()

    def test_to_openai_function(self):
        tool = PDFExtractTool()
        fn = tool.to_openai_function()
        assert fn["type"] == "function"
        assert fn["function"]["name"] == "pdf_extract"


class TestParsePages:
    def test_single_page(self):
        assert _parse_pages("3", 10) == [2]

    def test_range(self):
        assert _parse_pages("1-5", 10) == [0, 1, 2, 3, 4]

    def test_comma_separated(self):
        assert _parse_pages("1,3,5", 10) == [0, 2, 4]

    def test_mixed(self):
        result = _parse_pages("1-3,5", 10)
        assert result == [0, 1, 2, 4]

    def test_out_of_range_clamped(self):
        # Page 20 is out of range for a 5-page doc
        assert _parse_pages("20", 5) == []

    def test_range_clamped_to_total(self):
        # "1-100" on a 3-page doc should only return 3 pages
        assert _parse_pages("1-100", 3) == [0, 1, 2]

    def test_duplicates_removed(self):
        result = _parse_pages("1,1,2,2", 5)
        assert result == [0, 1]

    def test_empty_string(self):
        assert _parse_pages("", 5) == []
