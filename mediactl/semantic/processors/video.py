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

Video processor (phase 05) — handles .mp4/.mov/.mkv/.avi/.webm. Video has no
text layer, so ``extract_content`` returns "" and analysis goes through the
overridden ``analyse_file``, which transcribes the file via the transcription
provider and feeds the transcript through the inherited ``analyse`` (LLM) step.

Video understanding goes through the audio track: OpenAI-compatible
transcription endpoints accept audio containers (including mp4), so no ffmpeg,
no subprocess — the semantic layer never executes shell commands. If no
transcription model is configured, or the transcript is empty, ``analyse_file``
returns None so the pipeline skips the asset (never fabricate).

The transcript is untrusted data: ``analyse`` wraps it in <data>...</data>.
"""
from __future__ import annotations

from pathlib import Path
from typing import TYPE_CHECKING

from mediactl.semantic.processors.base import SemanticProcessor
from mediactl.semantic.schemas import KnowledgeAnalysis

if TYPE_CHECKING:  # pragma: no cover - typing only
    from mediactl.semantic.providers import Providers


class VideoProcessor(SemanticProcessor):
    """Process video by transcribing its audio track, then analysing with the LLM."""

    version = "video-1"
    extensions = ("mp4", "mov", "mkv", "avi", "webm")

    def supports(self, extension: str) -> bool:
        return extension in self.extensions

    def extract_content(self, file_path: Path) -> str:
        return ""  # video has no text layer; analysis goes through analyse_file

    def analyse_file(
        self, file_path: Path, providers: "Providers"  # noqa: UP037 - TYPE_CHECKING-only import
    ) -> KnowledgeAnalysis | None:
        if providers.transcription is None:
            return None  # no transcription model configured -> skip (safe default)
        transcript = providers.transcription.transcribe(file_path)  # may raise ProviderError -> propagate
        if transcript == "":
            return None
        return self.analyse(transcript, providers.llm)  # may raise ValidationError
