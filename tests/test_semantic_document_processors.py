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

from mediactl.semantic.processors.document import TextProcessor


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
