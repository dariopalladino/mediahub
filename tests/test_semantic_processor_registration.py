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

Guard for import-time processor registration (phase 02 + phase 05). This module
has NO autouse registry reset: it asserts the production wiring in
``mediactl/semantic/processors/__init__.py`` populates ``_REGISTRY`` on import,
so a deleted or renamed ``register(...)`` call fails CI instead of silently
skipping every file in the real pipeline.
"""
from __future__ import annotations

import mediactl.semantic.processors as processors
from mediactl.semantic.processors.audio import AudioProcessor
from mediactl.semantic.processors.document import DocxProcessor, PdfProcessor, TextProcessor
from mediactl.semantic.processors.image import ImageProcessor
from mediactl.semantic.processors.video import VideoProcessor


def test_import_time_registration_populates_registry() -> None:
    """After a plain import (no test scaffolding), every registered extension dispatches."""
    assert isinstance(processors.processor_for("pdf"), PdfProcessor)
    assert isinstance(processors.processor_for("docx"), DocxProcessor)
    assert isinstance(processors.processor_for("txt"), TextProcessor)
    assert isinstance(processors.processor_for("md"), TextProcessor)
    assert isinstance(processors.processor_for("jpg"), ImageProcessor)
    assert isinstance(processors.processor_for("png"), ImageProcessor)
    assert isinstance(processors.processor_for("mp3"), AudioProcessor)
    assert isinstance(processors.processor_for("wav"), AudioProcessor)
    assert isinstance(processors.processor_for("mp4"), VideoProcessor)
    assert isinstance(processors.processor_for("webm"), VideoProcessor)


def test_import_time_registration_covers_all_six_processors() -> None:
    """Exactly the six processor classes (phase 02 + phase 05) are registered, each once."""
    classes = {type(p) for p in processors.all_processors()}
    assert classes == {TextProcessor, PdfProcessor, DocxProcessor, ImageProcessor, AudioProcessor, VideoProcessor}
