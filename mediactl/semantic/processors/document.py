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

Text document processor (phase 02) — handles .txt and .md files.
``extract_content`` must not raise: unreadable or non-UTF-8 files return ""
so the pipeline skips them (never fabricate). ``analyse`` and
``analyse_file`` are inherited from the base class."""
from __future__ import annotations

from pathlib import Path

import docx  # python-docx, imported as `docx`
import fitz  # pymupdf, imported as `fitz`

from mediactl.semantic.processors.base import SemanticProcessor


class TextProcessor(SemanticProcessor):
    """Process plain-text documents (.txt, .md) through the LLM."""

    version = "text-1"
    extensions = ("txt", "md")

    def supports(self, extension: str) -> bool:
        return extension in self.extensions

    def extract_content(self, file_path: Path) -> str:
        try:
            return file_path.read_text(encoding="utf-8")
        except (OSError, UnicodeDecodeError):
            return ""  # unreadable or non-UTF-8 -> skip (never fabricate)


class PdfProcessor(SemanticProcessor):
    """Process PDF documents by extracting their text layer."""

    version = "pdf-1"
    extensions = ("pdf",)

    def supports(self, extension: str) -> bool:
        return extension == "pdf"

    def extract_content(self, file_path: Path) -> str:
        try:
            doc = fitz.open(str(file_path))
        except Exception:
            return ""
        try:
            pages = [page.get_text() for page in doc]
        except Exception:
            return ""
        finally:
            doc.close()
        return "\n\n".join(page for page in pages if page.strip())


class DocxProcessor(SemanticProcessor):
    """Process DOCX documents by extracting paragraphs and tables."""

    version = "docx-1"
    extensions = ("docx",)

    def supports(self, extension: str) -> bool:
        return extension == "docx"

    def extract_content(self, file_path: Path) -> str:
        try:
            d = docx.Document(str(file_path))
        except Exception:
            return ""
        parts: list[str] = []
        for para in d.paragraphs:
            if para.text.strip():
                parts.append(para.text)
        for table in d.tables:
            for row in table.rows:
                cells = [cell.text.strip() for cell in row.cells]
                if any(cells):
                    parts.append(" | ".join(cells))
        return "\n".join(parts)
