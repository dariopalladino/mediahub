"""
    Local-first media indexing and deduplication CLI.
    Copyright (C) 2026  Dario Palladino

    This program is free software: you can redistribute it and/or modify
    it under the terms of the GNU General Public License as published by
    the Free Software Foundation, either version 3 of the License, or
    (at your option) any later version.

    This program is distributed in the hope that it will be useful,
    but WITHOUT ANY WARRANTY; without even the implied warranty of
    MERCHANTABILITY or FITNESS FOR A PARTICULAR PURPOSE.  See the
    GNU General Public License for more details.

    You should have received a copy of the GNU General Public License
    along with this program.  If not, see <http://www.gnu.org/licenses/>.

Unit tests for the concrete document processors (phase 02). No DB, no
pipeline — the processor is exercised directly."""
from __future__ import annotations

from pathlib import Path

from mediactl.semantic.processors.document import (
    DocxProcessor,
    PdfProcessor,
    TextProcessor,
)


def _make_pdf(path: Path, text: str) -> None:
    import fitz

    doc = fitz.open()  # new empty PDF
    page = doc.new_page()
    page.insert_text((72, 72), text)
    doc.save(str(path))
    doc.close()


def _make_docx(path: Path) -> None:
    import docx

    d = docx.Document()
    d.add_paragraph("First paragraph.")
    d.add_paragraph("Second paragraph.")
    table = d.add_table(rows=1, cols=2)
    table.rows[0].cells[0].text = "Alice"
    table.rows[0].cells[1].text = "Engineer"
    d.save(str(path))


def _make_blank_pdf(path: Path) -> None:
    """Write a valid PDF with one page and no text layer (a scanned-page stand-in)."""
    import fitz

    doc = fitz.open()  # new empty PDF
    doc.new_page()  # a page with no inserted text -> get_text() is empty/whitespace
    doc.save(str(path))
    doc.close()


def test_text_processor_extracts_utf8(tmp_path):
    path = tmp_path / "notes.txt"
    text = "hello world\nsecond line — ünïcödé ✓\n"
    path.write_text(text, encoding="utf-8")
    assert TextProcessor().extract_content(path) == text


def test_text_processor_supports_txt_and_md():
    proc = TextProcessor()
    assert proc.supports("txt") is True
    assert proc.supports("md") is True
    assert proc.supports("pdf") is False


def test_text_processor_undecodable_returns_empty(tmp_path):
    path = tmp_path / "binary.txt"
    path.write_bytes(b"\xff\xfe\x00invalid-utf8")
    assert TextProcessor().extract_content(path) == ""


def test_pdf_processor_extracts_text(tmp_path):
    path = tmp_path / "doc.pdf"
    _make_pdf(path, "Hello PDF world")
    assert "Hello PDF world" in PdfProcessor().extract_content(path)


def test_docx_processor_extracts_paragraphs_and_table(tmp_path):
    path = tmp_path / "doc.docx"
    _make_docx(path)
    text = DocxProcessor().extract_content(path)
    assert "First paragraph." in text
    assert "Second paragraph." in text
    assert "Alice | Engineer" in text


def test_corrupt_pdf_skips(tmp_path):
    path = tmp_path / "corrupt.pdf"
    path.write_bytes(b"%PDF-1.4 this is not a real pdf body")
    assert PdfProcessor().extract_content(path) == ""


def test_scanned_pdf_without_text_layer_returns_empty(tmp_path):
    """A valid PDF with no text layer (scanned page) extracts "" -> pipeline skips it."""
    path = tmp_path / "scanned.pdf"
    _make_blank_pdf(path)
    assert PdfProcessor().extract_content(path) == ""


def test_corrupt_docx_returns_empty(tmp_path):
    path = tmp_path / "corrupt.docx"
    path.write_bytes(b"not a zip, not a docx")
    assert DocxProcessor().extract_content(path) == ""
