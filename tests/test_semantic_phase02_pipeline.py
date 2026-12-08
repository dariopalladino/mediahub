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

Phase-02 pipeline integration tests: registry dispatch, image end-to-end via
the vision hook, skip-on-no-vision, fail-on-vision-error, and cross-media
embeddings (a text file and an image both get records with vec rows).

No real AI: the real processors plus fake LLM/vision/embedding providers.
"""
from __future__ import annotations

import json
from pathlib import Path

import pytest
from sqlmodel import Session, select

import mediactl.semantic.processors as processors
from mediactl.db.models import File
from mediactl.db.session import get_session, init_db
from mediactl.semantic.models import KnowledgeRecord, SemanticAssetState
from mediactl.semantic.providers import Providers
from mediactl.semantic.providers.base import (
    EmbeddingModel,
    LanguageModel,
    ProviderError,
    VisionModel,
)

DIM = 8


class FakeLLM(LanguageModel):
    """LanguageModel fake returning a fixed response; counts calls."""

    name = "fake-llm"

    def __init__(self, response: str) -> None:
        self.response = response
        self.calls: list[tuple[str, str]] = []

    def complete(self, system: str, user: str) -> str:
        self.calls.append((system, user))
        return self.response


class FakeEmbedding(EmbeddingModel):
    """EmbeddingModel fake returning a fixed-length vector per text."""

    name = "fake-embed"
    dimension: int = DIM

    def __init__(self, length: int | None = None) -> None:
        self.length = length if length is not None else DIM

    def embed(self, texts: list[str]) -> list[list[float]]:
        return [[float(i % 3) / DIM] * self.length for i, _ in enumerate(texts)]


class FakeVision(VisionModel):
    """VisionModel fake returning a fixed description."""

    name = "fake-vision"

    def describe(self, image_bytes: bytes) -> str:
        return "A described image."


class FailingVision(VisionModel):
    """VisionModel fake that raises, to exercise per-asset failure isolation."""

    name = "failing-vision"

    def describe(self, image_bytes: bytes) -> str:
        raise ProviderError("vision backend exploded")


VALID_RESPONSE = json.dumps({"title": "Image Title", "summary": "A described image."})


def _make_providers(
    llm_response: str = VALID_RESPONSE, vision: VisionModel | None = None
) -> Providers:
    return Providers(
        llm=FakeLLM(llm_response),
        vision=vision,
        embedding=FakeEmbedding(),
        transcription=None,
    )


def _sha256_hex(path: Path) -> str:
    """The sha256 of a file's current bytes (what dedupe would store)."""
    import hashlib

    return hashlib.sha256(path.read_bytes()).hexdigest()


def _add_file(
    session: Session,
    path: str,
    sha256: str | None = None,
    md5: str | None = None,
) -> int:
    """Insert a File row and return its id (captured before the session closes)."""
    f = File(
        path=path,
        filename=Path(path).name,
        extension=Path(path).suffix.lstrip("."),
        size_bytes=100,
        sha256=sha256,
        md5=md5,
        first_seen_at="2020-01-01T00:00:00+00:00",
        last_seen_at="2020-01-01T00:00:00+00:00",
        indexed_at="2020-01-01T00:00:00+00:00",
        created_at="2020-01-01T00:00:00+00:00",
        scan_status="indexed",
    )
    session.add(f)
    session.commit()
    session.refresh(f)
    return f.id


def _make_pdf(path: Path, text: str) -> None:
    """Write a real single-page PDF with ``text`` in its text layer."""
    import fitz

    doc = fitz.open()  # new empty PDF
    page = doc.new_page()
    page.insert_text((72, 72), text)
    doc.save(str(path))
    doc.close()


def _make_docx(path: Path) -> None:
    """Write a real DOCX with two paragraphs and one table row."""
    import docx

    d = docx.Document()
    d.add_paragraph("First paragraph.")
    d.add_paragraph("Second paragraph.")
    table = d.add_table(rows=1, cols=2)
    table.rows[0].cells[0].text = "Alice"
    table.rows[0].cells[1].text = "Engineer"
    d.save(str(path))


@pytest.fixture(autouse=True)
def _clean_registry(monkeypatch):
    """Give every test a fresh, empty processor registry."""
    monkeypatch.setattr(processors, "_REGISTRY", {})


@pytest.fixture
def db(tmp_path: Path):
    """Fresh temp DB per test, with the vec table at DIM dimensions."""
    init_db(tmp_path / "test.db", embedding_dimension=DIM)


def test_registry_dispatches_document_and_image() -> None:
    """After import-time registration, processor_for returns the right classes."""
    # Re-register the real processors (the autouse fixture wiped the registry).
    import mediactl.semantic.processors as p
    from mediactl.semantic.processors import processor_for
    from mediactl.semantic.processors.document import DocxProcessor, PdfProcessor, TextProcessor
    from mediactl.semantic.processors.image import ImageProcessor

    for cls in (TextProcessor, PdfProcessor, DocxProcessor, ImageProcessor):
        p.register(cls)

    assert isinstance(processor_for("txt"), TextProcessor)
    assert isinstance(processor_for("md"), TextProcessor)
    assert isinstance(processor_for("PDF"), PdfProcessor)  # case-insensitive
    assert isinstance(processor_for("docx"), DocxProcessor)
    assert isinstance(processor_for(".jpg"), ImageProcessor)  # leading dot stripped


def test_pipeline_processes_image_with_vision(db: None, tmp_path: Path) -> None:
    """An image file flows end-to-end through the vision hook to a record + vec row."""
    import mediactl.semantic.processors as p
    from mediactl.semantic.pipeline import run_pipeline
    from mediactl.semantic.processors.image import ImageProcessor

    p.register(ImageProcessor)
    img = tmp_path / "pic.png"
    img.write_bytes(b"\x89PNG fake image bytes")

    with get_session() as session:
        _add_file(session, str(img), sha256=_sha256_hex(img))

    providers = _make_providers(vision=FakeVision())
    result = run_pipeline(get_session, providers)

    assert result == {"processed": 1, "skipped": 0, "failed": 0}
    with get_session() as session:
        rec = session.exec(
            select(KnowledgeRecord).where(KnowledgeRecord.sha256 == _sha256_hex(img))
        ).one()
        assert rec.status == "done" and rec.title == "Image Title"


def test_pipeline_skips_image_without_vision(db: None, tmp_path: Path) -> None:
    """REVIEW FOCUS #3: image with no vision model -> skipped, not failed."""
    import mediactl.semantic.processors as p
    from mediactl.semantic.pipeline import run_pipeline
    from mediactl.semantic.processors.image import ImageProcessor

    p.register(ImageProcessor)
    img = tmp_path / "pic.png"
    img.write_bytes(b"\x89PNG fake image bytes")

    with get_session() as session:
        _add_file(session, str(img), sha256=_sha256_hex(img))

    providers = _make_providers(vision=None)
    result = run_pipeline(get_session, providers)

    assert result == {"processed": 0, "skipped": 1, "failed": 0}
    with get_session() as session:
        assert len(session.exec(select(KnowledgeRecord)).all()) == 0


def test_pipeline_image_vision_error_fails_asset(db: None, tmp_path: Path) -> None:
    """REVIEW FOCUS #4: a configured vision that raises marks the asset failed."""
    import mediactl.semantic.processors as p
    from mediactl.semantic.pipeline import run_pipeline
    from mediactl.semantic.processors.image import ImageProcessor

    p.register(ImageProcessor)
    img = tmp_path / "pic.png"
    img.write_bytes(b"\x89PNG fake image bytes")

    with get_session() as session:
        file_id = _add_file(session, str(img), sha256=_sha256_hex(img))

    providers = _make_providers(vision=FailingVision())
    result = run_pipeline(get_session, providers)

    assert result == {"processed": 0, "skipped": 0, "failed": 1}
    with get_session() as session:
        state = session.exec(
            select(SemanticAssetState).where(SemanticAssetState.file_id == file_id)
        ).one()
        assert state.status == "failed" and state.error is not None


def test_cross_media_embeddings(db: None, tmp_path: Path) -> None:
    """REVIEW FOCUS #5 (spec acceptance): a text file AND an image both get records
    with vec rows — embeddings work across media types."""
    import sqlite3
    import struct

    import mediactl.semantic.processors as p
    from mediactl.semantic.models import load_vec_extension
    from mediactl.semantic.pipeline import run_pipeline
    from mediactl.semantic.processors.document import TextProcessor
    from mediactl.semantic.processors.image import ImageProcessor

    p.register(TextProcessor)
    p.register(ImageProcessor)

    txt = tmp_path / "note.txt"
    txt.write_text("hello world", encoding="utf-8")
    img = tmp_path / "pic.png"
    img.write_bytes(b"\x89PNG fake image bytes")

    with get_session() as session:
        _add_file(session, str(txt), sha256=_sha256_hex(txt))
        _add_file(session, str(img), sha256=_sha256_hex(img))

    providers = _make_providers(vision=FakeVision())
    result = run_pipeline(get_session, providers)

    assert result == {"processed": 2, "skipped": 0, "failed": 0}

    with get_session() as session:
        recs = session.exec(select(KnowledgeRecord)).all()
    assert len(recs) == 2

    # Both records have a vec row of the right dimension.
    with sqlite3.connect(tmp_path / "test.db") as conn:
        load_vec_extension(conn)  # per-connection extension; required to read vec_knowledge
        rows = conn.execute("SELECT embedding FROM vec_knowledge").fetchall()
    assert len(rows) == 2
    for (blob,) in rows:
        vec = json.loads(blob) if isinstance(blob, str) else list(struct.unpack(f"<{DIM}f", blob))
        assert len(vec) == DIM


def test_pipeline_processes_pdf_and_docx(db: None, tmp_path: Path) -> None:
    """PDF and DOCX flow end-to-end through the pipeline to records + vec rows."""
    import sqlite3
    import struct

    import mediactl.semantic.processors as p
    from mediactl.semantic.models import load_vec_extension
    from mediactl.semantic.pipeline import run_pipeline
    from mediactl.semantic.processors.document import DocxProcessor, PdfProcessor

    p.register(PdfProcessor)
    p.register(DocxProcessor)

    pdf = tmp_path / "doc.pdf"
    _make_pdf(pdf, "Hello PDF world")
    docx = tmp_path / "doc.docx"
    _make_docx(docx)

    with get_session() as session:
        _add_file(session, str(pdf), sha256=_sha256_hex(pdf))
        _add_file(session, str(docx), sha256=_sha256_hex(docx))

    providers = _make_providers()
    result = run_pipeline(get_session, providers)

    assert result == {"processed": 2, "skipped": 0, "failed": 0}

    with get_session() as session:
        recs = session.exec(select(KnowledgeRecord)).all()
    assert len(recs) == 2

    # Both records have a vec row of the right dimension.
    with sqlite3.connect(tmp_path / "test.db") as conn:
        load_vec_extension(conn)  # per-connection extension; required to read vec_knowledge
        rows = conn.execute("SELECT embedding FROM vec_knowledge").fetchall()
    assert len(rows) == 2
    for (blob,) in rows:
        vec = json.loads(blob) if isinstance(blob, str) else list(struct.unpack(f"<{DIM}f", blob))
        assert len(vec) == DIM
