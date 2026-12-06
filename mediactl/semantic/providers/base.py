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

Provider-agnostic AI model interfaces. The semantic pipeline depends only on
these ABCs, so the backend (Ollama, vLLM, LM Studio, llama.cpp server, ...)
is swappable without touching pipeline code.
"""
from __future__ import annotations

from abc import ABC, abstractmethod
from pathlib import Path


class ProviderError(Exception):
    """Raised on any AI backend failure. Never partial data."""


class LanguageModel(ABC):
    """Text completion model."""

    name: str

    @abstractmethod
    def complete(self, system: str, user: str) -> str:
        """Return the model's text response for a system + user prompt."""


class VisionModel(ABC):
    """Image description model."""

    name: str

    @abstractmethod
    def describe(self, image_bytes: bytes) -> str:
        """Return a text description of the given image."""


class EmbeddingModel(ABC):
    """Text embedding model."""

    name: str
    dimension: int

    @abstractmethod
    def embed(self, texts: list[str]) -> list[list[float]]:
        """Return one vector per input text, in order."""


class TranscriptionModel(ABC):
    """Audio transcription model."""

    name: str

    @abstractmethod
    def transcribe(self, audio_path: Path) -> str:
        """Return the transcription of the audio file at audio_path."""
