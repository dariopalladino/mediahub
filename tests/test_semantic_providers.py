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

Tests for the provider-agnostic AI abstraction and its litellm backend.

Most tests are unit tests with monkeypatched litellm calls. A small subset is
opt-in live integration (real backend) when RUN_SEMANTIC_INTEGRATION=1."""
from __future__ import annotations

import os
import types
from pathlib import Path

import pytest

from mediactl.config import Config, ConfigError, SemanticConfig, load_config
from mediactl.semantic.providers import Providers, build_providers
from mediactl.semantic.providers.base import LanguageModel, ProviderError

BASE_URL = os.getenv("SEMANTIC_TEST_BASE_URL", "https://aiserver-v2.family.lan:1604")
TEXT_MODEL = os.getenv("SEMANTIC_TEST_LLM_MODEL", "lm_studio/sh-qwen3.8-27b")
EMBEDDING_MODEL = os.getenv("SEMANTIC_TEST_EMBEDDING_MODEL", "ollama/qwen3-embedding:4b")
VISION_MODEL = os.getenv("SEMANTIC_TEST_VISION_MODEL", "")
LIVE_API_KEY = os.getenv("LITELLM_API_KEY", "")
IMAGE_FILE = Path(__file__).with_name("IMG_20240503_155009.jpg")
SEMANTIC_TEST_CA_BUNDLE = Path(__file__).parent.with_name("ca-family-bundle.pem")


def _configure_tls_bundle_from_env() -> None:
    bundle_path = SEMANTIC_TEST_CA_BUNDLE
    if not bundle_path.exists():
        pytest.skip(
            f"SEMANTIC_TEST_CA_BUNDLE points to a missing file: {bundle_path}"
        )
    os.environ["SSL_CERT_FILE"] = str(bundle_path)
    os.environ["REQUESTS_CA_BUNDLE"] = str(bundle_path)


def _require_live_semantic_env(*, require_vision: bool = False) -> None:
    if os.getenv("RUN_SEMANTIC_INTEGRATION", "") != "1":
        pytest.skip("Set RUN_SEMANTIC_INTEGRATION=1 to run live semantic integration tests.")
    if not LIVE_API_KEY:
        pytest.skip("Set LITELLM_API_KEY to run live semantic integration tests.")
    if require_vision and not VISION_MODEL:
        pytest.skip("Set SEMANTIC_TEST_VISION_MODEL to run live vision integration tests.")
    _configure_tls_bundle_from_env()


def _make_cfg(
    base_url: str = BASE_URL,
    remote_authorized: bool = True,
    vision_model: str = "",
    api_key: str = "test-api-key",
) -> Config:
    return Config(
        semantic=SemanticConfig(
            enabled=True,
            base_url=base_url,
            api_key=api_key,
            llm_model=TEXT_MODEL,
            vision_model=vision_model,
            embedding_model=EMBEDDING_MODEL,
            transcription_model="",
            embedding_dimension=1536,
            remote_authorized=remote_authorized,
        )
    )


def test_complete_returns_content():
    _require_live_semantic_env()
    providers = build_providers(_make_cfg(api_key=LIVE_API_KEY))
    result = providers.llm.complete("just respond with hello", "hello")
    assert "hello" in result.strip().lower()


def test_describe_returns_content() -> None:
    _require_live_semantic_env(require_vision=True)
    providers = build_providers(_make_cfg(vision_model=VISION_MODEL, api_key=LIVE_API_KEY))
    assert providers.vision is not None
    description = providers.vision.describe(IMAGE_FILE.read_bytes())
    assert description.strip() != ""


def test_embed_returns_vectors(monkeypatch):
    import litellm

    def fake_embedding(**kwargs):
        return types.SimpleNamespace(
            data=[types.SimpleNamespace(embedding=[0.1, 0.2]) for _ in kwargs["input"]]
        )

    monkeypatch.setattr(litellm, "embedding", fake_embedding)
    providers = build_providers(_make_cfg())
    vectors = providers.embedding.embed(["a", "b", "c"])
    assert len(vectors) == 3
    assert all(len(v) == 2 for v in vectors)


def test_provider_error_on_backend_failure(monkeypatch):
    import litellm

    def fake_completion(**kwargs):
        raise RuntimeError("backend down")

    monkeypatch.setattr(litellm, "completion", fake_completion)
    providers = build_providers(_make_cfg())
    with pytest.raises(ProviderError):
        providers.llm.complete("system prompt", "user prompt")


def test_complete_empty_choices_raises_provider_error(monkeypatch):
    """A 200 response with an empty choices array (safety refusal / proxy
    soft-failure) must raise ProviderError, not a raw IndexError."""
    import litellm

    def fake_completion(**kwargs):
        return types.SimpleNamespace(choices=[])

    monkeypatch.setattr(litellm, "completion", fake_completion)
    providers = build_providers(_make_cfg())
    with pytest.raises(ProviderError):
        providers.llm.complete("system prompt", "user prompt")


def test_embed_missing_data_raises_provider_error(monkeypatch):
    """A 200 response missing .data/.embedding must raise ProviderError, not
    a raw AttributeError."""
    import litellm

    def fake_embedding(**kwargs):
        return types.SimpleNamespace()  # no .data attribute at all

    monkeypatch.setattr(litellm, "embedding", fake_embedding)
    providers = build_providers(_make_cfg())
    with pytest.raises(ProviderError):
        providers.embedding.embed(["a", "b"])


def test_remote_requires_authorization():
    with pytest.raises(ConfigError):
        build_providers(_make_cfg(base_url="https://api.example.com", remote_authorized=False))


def test_local_default_needs_no_authorization():
    providers = build_providers(_make_cfg(base_url="http://localhost:11434", remote_authorized=False))
    assert isinstance(providers, Providers)
    assert isinstance(providers.llm, LanguageModel)


def test_config_parses_semantic_section(tmp_path):
    cfg_file = tmp_path / "config.yaml"
    cfg_file.write_text(
        """
local:
  path: /tmp/media
moc:
  output_dir: ./vault
semantic:
  enabled: true
  base_url: http://192.168.1.50:11434
  llm_model: qwen2.5
  embedding_model: nomic-embed-text
  embedding_dimension: 768
"""
    )
    cfg = load_config(cfg_file)
    assert cfg.semantic.enabled is True
    assert cfg.semantic.base_url == "http://192.168.1.50:11434"
    assert cfg.semantic.llm_model == "qwen2.5"
    assert cfg.semantic.embedding_model == "nomic-embed-text"
    assert cfg.semantic.embedding_dimension == 768
