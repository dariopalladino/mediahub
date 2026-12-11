"""Unit tests for AudioProcessor and VideoProcessor (phase 05).

No DB, no pipeline — the processors are exercised directly with fake
providers. Mirrors tests/test_semantic_image_processor.py's fake-provider
pattern: a fake transcription model implementing TranscriptionModel and a
fake LLM.
"""
from __future__ import annotations

import json
from pathlib import Path

import pytest

from mediactl.semantic.processors.audio import AudioProcessor
from mediactl.semantic.processors.video import VideoProcessor
from mediactl.semantic.providers import Providers
from mediactl.semantic.providers.base import (
    EmbeddingModel,
    LanguageModel,
    ProviderError,
    TranscriptionModel,
)

AUDIO_BYTES = b"\xff\xfb fake audio bytes"
VIDEO_BYTES = b"\x00\x00\x00 fake video container bytes"

VALID_RESPONSE = json.dumps({"title": "Audio Title", "summary": "A transcribed recording."})


class FakeLLM(LanguageModel):
    name = "fake-llm"

    def __init__(self, response: str) -> None:
        self.response = response
        self.calls: list[tuple[str, str]] = []

    def complete(self, system: str, user: str) -> str:
        self.calls.append((system, user))
        return self.response


class FakeTranscription(TranscriptionModel):
    name = "fake-transcription"

    def __init__(self, transcript: str) -> None:
        self.transcript = transcript

    def transcribe(self, audio_path: Path) -> str:
        return self.transcript


class FailingTranscription(TranscriptionModel):
    name = "failing-transcription"

    def transcribe(self, audio_path: Path) -> str:
        raise ProviderError("transcription backend exploded")


class _NoEmbed(EmbeddingModel):
    name = "no-embed"
    dimension: int = 8

    def embed(self, texts: list[str]) -> list[list[float]]:
        return [[0.0] * self.dimension for _ in texts]


def _providers(
    transcription: TranscriptionModel | None, llm_response: str = VALID_RESPONSE
) -> Providers:
    return Providers(
        llm=FakeLLM(llm_response),
        vision=None,
        embedding=_NoEmbed(),
        transcription=transcription,
    )


# --- AudioProcessor ---------------------------------------------------------


def test_audio_analyse_file_uses_transcript(tmp_path: Path) -> None:
    p = tmp_path / "a.mp3"
    p.write_bytes(AUDIO_BYTES)
    llm = FakeLLM(VALID_RESPONSE)
    providers = Providers(
        llm=llm,
        vision=None,
        embedding=_NoEmbed(),
        transcription=FakeTranscription("Hello from the transcript."),
    )

    analysis = AudioProcessor().analyse_file(p, providers)

    assert analysis is not None
    assert analysis.title == "Audio Title"
    assert len(llm.calls) == 1
    # The transcript must flow through self.analyse, wrapped in <data>...</data>.
    assert "Hello from the transcript." in llm.calls[0][1]
    assert llm.calls[0][1].startswith("<data>")
    assert llm.calls[0][1].endswith("</data>")


def test_audio_skips_without_transcription_model(tmp_path: Path) -> None:
    p = tmp_path / "a.mp3"
    p.write_bytes(AUDIO_BYTES)

    assert AudioProcessor().analyse_file(p, _providers(transcription=None)) is None


def test_audio_skips_empty_transcript(tmp_path: Path) -> None:
    p = tmp_path / "a.wav"
    p.write_bytes(AUDIO_BYTES)

    assert AudioProcessor().analyse_file(p, _providers(transcription=FakeTranscription(""))) is None


def test_audio_provider_error_propagates(tmp_path: Path) -> None:
    p = tmp_path / "a.m4a"
    p.write_bytes(AUDIO_BYTES)

    with pytest.raises(ProviderError):
        AudioProcessor().analyse_file(p, _providers(transcription=FailingTranscription()))


def test_audio_supports() -> None:
    p = AudioProcessor()
    assert p.supports("mp3") is True
    assert p.supports("wav") is True
    assert p.supports("txt") is False


def test_audio_extract_content_returns_empty() -> None:
    assert AudioProcessor().extract_content(Path("a.mp3")) == ""


# --- VideoProcessor ---------------------------------------------------------


def test_video_analyse_file_uses_transcript(tmp_path: Path) -> None:
    p = tmp_path / "a.mp4"
    p.write_bytes(VIDEO_BYTES)
    llm = FakeLLM(VALID_RESPONSE)
    providers = Providers(
        llm=llm,
        vision=None,
        embedding=_NoEmbed(),
        transcription=FakeTranscription("Video narration transcript."),
    )

    analysis = VideoProcessor().analyse_file(p, providers)

    assert analysis is not None
    assert analysis.title == "Audio Title"
    assert len(llm.calls) == 1
    # The transcript must flow through self.analyse, wrapped in <data>...</data>.
    assert "Video narration transcript." in llm.calls[0][1]
    assert llm.calls[0][1].startswith("<data>")
    assert llm.calls[0][1].endswith("</data>")


def test_video_skips_without_transcription_model(tmp_path: Path) -> None:
    p = tmp_path / "a.mp4"
    p.write_bytes(VIDEO_BYTES)

    assert VideoProcessor().analyse_file(p, _providers(transcription=None)) is None


def test_video_skips_empty_transcript(tmp_path: Path) -> None:
    p = tmp_path / "a.webm"
    p.write_bytes(VIDEO_BYTES)

    assert VideoProcessor().analyse_file(p, _providers(transcription=FakeTranscription(""))) is None


def test_video_provider_error_propagates(tmp_path: Path) -> None:
    p = tmp_path / "a.mov"
    p.write_bytes(VIDEO_BYTES)

    with pytest.raises(ProviderError):
        VideoProcessor().analyse_file(p, _providers(transcription=FailingTranscription()))


def test_video_supports() -> None:
    p = VideoProcessor()
    assert p.supports("mp4") is True
    assert p.supports("webm") is True
    assert p.supports("jpg") is False


def test_video_extract_content_returns_empty() -> None:
    assert VideoProcessor().extract_content(Path("a.mp4")) == ""
