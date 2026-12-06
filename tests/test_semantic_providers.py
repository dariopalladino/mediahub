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
litellm functions are monkeypatched — no real AI server is needed."""
from __future__ import annotations

import types

import pytest

from mediactl.config import Config, ConfigError, SemanticConfig, load_config
from mediactl.semantic.providers import Providers, build_providers
from mediactl.semantic.providers.base import LanguageModel, ProviderError


def _make_cfg(base_url: str = "http://localhost:11434", remote_authorized: bool = False) -> Config:
    return Config(
        semantic=SemanticConfig(
            enabled=True,
            base_url=base_url,
            llm_model="qwen2.5",
            vision_model="",
            embedding_model="nomic-embed-text",
            transcription_model="",
            embedding_dimension=384,
            remote_authorized=remote_authorized,
        )
    )


def test_complete_returns_content(monkeypatch):
    import litellm

    calls: dict = {}

    def fake_completion(**kwargs):
        calls.update(kwargs)
        return types.SimpleNamespace(
            choices=[types.SimpleNamespace(message=types.SimpleNamespace(content="hello"))]
        )

    monkeypatch.setattr(litellm, "completion", fake_completion)
    providers = build_providers(_make_cfg())
    result = providers.llm.complete("system prompt", "user prompt")
    assert result == "hello"
    assert calls["model"] == "openai/qwen2.5"
    assert calls["api_base"].startswith("http://localhost:11434")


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
    providers = build_providers(_make_cfg())  # localhost base_url, gate False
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
