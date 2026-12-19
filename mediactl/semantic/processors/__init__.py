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

Semantic processor registry. Maps lowercase file extensions (without dot) to
processor classes and instantiates on demand. Phase 02 registers the concrete
document/image processors at import time (phase 05 adds audio/video) so the
production pipeline can analyse real files; tests reset _REGISTRY per test and
register explicitly.
"""
from __future__ import annotations

from mediactl.semantic.processors.audio import AudioProcessor
from mediactl.semantic.processors.base import SemanticProcessor
from mediactl.semantic.processors.document import DocxProcessor, PdfProcessor, TextProcessor
from mediactl.semantic.processors.image import ImageProcessor
from mediactl.semantic.processors.video import VideoProcessor

# extension (lowercase, no dot) -> processor class.
_REGISTRY: dict[str, type[SemanticProcessor]] = {}


def register(processor_cls: type[SemanticProcessor]) -> None:
    """Register a processor class for each extension in its ``extensions``.

    Later registrations for the same extension override earlier ones.
    """
    for ext in processor_cls.extensions:
        # Match the lookup key exactly (lowercase, no leading dot) so a processor
        # declaring extensions = (".txt",) registers under "txt" and is found.
        _REGISTRY[ext.lower().lstrip(".")] = processor_cls


def processor_for(extension: str) -> SemanticProcessor | None:
    """Return a fresh instance of the processor for ``extension``, or None.

    Args:
        extension: File extension, any case; looked up lowercase without dot.
            A leading dot is stripped if present.
    """
    key = extension.lower().lstrip(".")
    cls = _REGISTRY.get(key)
    return cls() if cls is not None else None


def all_processors() -> list[SemanticProcessor]:
    """Return one fresh instance of every registered processor class.

    A class registered for several extensions appears only once, in
    registration order.
    """
    seen: list[type[SemanticProcessor]] = []
    for cls in _REGISTRY.values():
        if cls not in seen:
            seen.append(cls)
    return [cls() for cls in seen]


# Phase 02 + phase 05: register the concrete processors so the production
# pipeline can analyse real files. Tests reset _REGISTRY per test and register
# explicitly.
for _cls in (TextProcessor, PdfProcessor, DocxProcessor, ImageProcessor, AudioProcessor, VideoProcessor):
    register(_cls)
