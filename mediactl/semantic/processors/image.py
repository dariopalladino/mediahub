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

Image processor (phase 02) — handles .jpg/.jpeg/.png/.gif/.webp. Images have
no text layer, so ``extract_content`` returns "" and analysis goes through the
overridden ``analyse_file``, which sends the raw bytes to a vision model and
feeds the description through the inherited ``analyse`` (LLM) step. If no
vision model is configured, or the file is unreadable, ``analyse_file``
returns None so the pipeline skips the asset (never fabricate)."""
from __future__ import annotations

from pathlib import Path
from typing import TYPE_CHECKING

from mediactl.semantic.processors.base import SemanticProcessor
from mediactl.semantic.schemas import KnowledgeAnalysis

if TYPE_CHECKING:  # pragma: no cover - typing only
    from mediactl.semantic.providers import Providers


class ImageProcessor(SemanticProcessor):
    """Process images by describing them with a vision model, then the LLM."""

    version = "image-1"
    extensions = ("jpg", "jpeg", "png", "gif", "webp")

    def supports(self, extension: str) -> bool:
        return extension in self.extensions

    def extract_content(self, file_path: Path) -> str:
        return ""  # images have no text layer; analysis goes through analyse_file

    def analyse_file(
        self, file_path: Path, providers: "Providers"  # noqa: UP037 - TYPE_CHECKING-only import
    ) -> KnowledgeAnalysis | None:
        if providers.vision is None:
            return None  # no vision model configured -> skip (safe default)
        try:
            image_bytes = file_path.read_bytes()
        except OSError:
            return None  # unreadable -> skip (mirrors extract_content contract)
        description = providers.vision.describe(image_bytes)  # may raise ProviderError -> propagate
        if description == "":
            return None
        return self.analyse(description, providers.llm)  # may raise ValidationError
