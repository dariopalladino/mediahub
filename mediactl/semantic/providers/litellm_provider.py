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

litellm-backed implementation of the provider-agnostic AI interfaces.
One code path for Ollama and any OpenAI-compatible endpoint (vLLM, LM Studio,
llama.cpp server): model ids are passed as "openai/<model>" with api_base set
to the endpoint's OpenAI-compatible API (Ollama: <base_url>/v1).

All litellm calls are module-level references (litellm.completion, ...) so
tests can monkeypatch them; no client objects to inject.
"""
from __future__ import annotations

import base64
import os
from io import BytesIO
from pathlib import Path

import litellm
from PIL import Image, ImageOps

from mediactl.semantic.providers.base import (
    EmbeddingModel,
    LanguageModel,
    ProviderError,
    TranscriptionModel,
    VisionModel,
)


def _sniff_image_mime(image_bytes: bytes) -> str:
    """Best-effort MIME type from magic bytes; used only for the data URL."""
    if image_bytes.startswith(b"\xff\xd8"):
        return "image/jpeg"
    if image_bytes.startswith(b"\x89PNG\r\n\x1a\n"):
        return "image/png"
    if image_bytes.startswith(b"GIF8"):
        return "image/gif"
    if image_bytes[:4] == b"RIFF" and image_bytes[8:12] == b"WEBP":
        return "image/webp"
    return "image/jpeg"


def _prepare_vision_image(image_bytes: bytes) -> bytes:
    """Normalize large images before sending them to a vision endpoint."""
    try:
        with Image.open(BytesIO(image_bytes)) as image:
            image.load()
            image = ImageOps.exif_transpose(image)
            if (
                image.width <= 2048
                and image.height <= 2048
                and len(image_bytes) <= 2 * 1024 * 1024
            ):
                return image_bytes
            image.thumbnail((2048, 2048), Image.Resampling.LANCZOS)
            output = BytesIO()
            image.convert("RGB").save(output, format="JPEG", quality=85, optimize=True)
            return output.getvalue()
    except Exception:
        return image_bytes


class LiteLLMProvider(LanguageModel, VisionModel, EmbeddingModel, TranscriptionModel):
    """Implements all four model ABCs on litellm against one base_url."""

    def __init__(
        self,
        llm_model: str,
        embedding_model: str,
        base_url: str = "http://localhost:11434",
        vision_model: str | None = None,
        transcription_model: str | None = None,
        dimension: int = 384,
        api_key: str | None = None,
        ca_bundle: str | None = None,
    ) -> None:
        self.base_url = base_url.rstrip("/")
        # Some deployments already configure <base_url>/v1; do not append it twice.
        self.api_base = (
            self.base_url
            if self.base_url.lower().endswith("/v1")
            else f"{self.base_url}/v1"
        )
        self.llm_model = llm_model
        self.vision_model = vision_model
        self.embedding_model = embedding_model
        self.transcription_model = transcription_model
        self.api_key = api_key
        if ca_bundle:
            bundle = Path(ca_bundle).expanduser()
            if not bundle.is_file():
                raise ProviderError(f"Semantic CA bundle not found: {bundle}")
            os.environ["SSL_CERT_FILE"] = str(bundle)
            os.environ["REQUESTS_CA_BUNDLE"] = str(bundle)
        # ABC attributes
        self.name = llm_model
        self.dimension = dimension

    def complete(self, system: str, user: str) -> str:
        try:
            resp = litellm.completion(
                model=f"{self.llm_model}",
                messages=[
                    {"role": "system", "content": system},
                    {"role": "user", "content": user},
                ],
                api_base=self.api_base,
                api_key=self.api_key,
                timeout=120.0,
            )
            # Parse inside the try: a 200 response with an empty/malformed
            # container (e.g. safety refusal) must surface as ProviderError,
            # not a raw IndexError/AttributeError.
            return resp.choices[0].message.content or ""
        except Exception as exc:  # noqa: BLE001 - wrap any backend failure
            raise ProviderError(f"LLM completion failed: {exc}") from exc

    def describe(self, image_bytes: bytes) -> str:
        if not self.vision_model:
            raise ProviderError("No vision model configured (semantic.vision_model is empty).")
        model_id = self.vision_model.lower()
        if "gpt-image" in model_id or "dall-e" in model_id:
            raise ProviderError(
                f"Vision model '{self.vision_model}' is image-generation-only, "
                "not an image-analysis/vision model."
            )
        prepared = _prepare_vision_image(image_bytes)
        data_url = f"data:{_sniff_image_mime(prepared)};base64,{base64.b64encode(prepared).decode('ascii')}"
        try:
            resp = litellm.completion(
                model=f"{self.vision_model}",
                messages=[
                    {
                        "role": "user",
                        "content": [
                            {"type": "text", "text": "Describe this image in detail."},
                            {"type": "image_url", "image_url": {"url": data_url}},
                        ],
                    }
                ],
                api_base=self.api_base,
                api_key=self.api_key,
                timeout=120.0,
            )
            # Parse inside the try: a 200 response with an empty/malformed
            # container (e.g. safety refusal) must surface as ProviderError,
            # not a raw IndexError/AttributeError.
            return resp.choices[0].message.content or ""
        except Exception as exc:  # noqa: BLE001 - wrap any backend failure
            raise ProviderError(f"Vision description failed: {exc}") from exc

    def embed(self, texts: list[str]) -> list[list[float]]:
        try:
            resp = litellm.embedding(
                model=f"{self.embedding_model}",
                input=texts,
                api_base=self.api_base,
                api_key=self.api_key,
                timeout=120.0,
            )
            # Parse inside the try: a 200 response with missing/malformed
            # .data/.embedding must surface as ProviderError, not a raw
            # AttributeError.
            vectors = [item.embedding for item in resp.data]
        except Exception as exc:  # noqa: BLE001 - wrap any backend failure
            raise ProviderError(f"Embedding failed: {exc}") from exc
        if len(vectors) != len(texts):
            raise ProviderError(
                f"Embedding backend returned {len(vectors)} vectors for {len(texts)} texts."
            )
        return vectors

    def transcribe(self, audio_path: Path) -> str:
        if not self.transcription_model:
            raise ProviderError("No transcription model configured (semantic.transcription_model is empty).")
        try:
            with audio_path.open("rb") as f:
                resp = litellm.transcription(
                    model=f"{self.transcription_model}",
                    file=f,
                    api_base=self.api_base,
                    api_key=self.api_key,
                    timeout=120.0,
                )
        except Exception as exc:  # noqa: BLE001 - wrap any backend failure
            raise ProviderError(f"Transcription failed: {exc}") from exc
        if isinstance(resp, dict):
            return resp.get("text", "") or ""
        return getattr(resp, "text", "") or ""
