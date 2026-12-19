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

Provider factory for the Semantic Knowledge Engine. Builds the concrete model
implementations from Config and enforces the ADR-002 remote gate: any non-local
base_url (not localhost / 127.0.0.1 / LAN) requires semantic.remote_authorized
to be true, otherwise ConfigError is raised. Local-first AI: content never
leaves the machine without explicit authorization.
"""
from __future__ import annotations

import ipaddress
from dataclasses import dataclass
from urllib.parse import urlparse

from mediactl.config import Config, ConfigError
from mediactl.semantic.providers.base import (
    EmbeddingModel,
    LanguageModel,
    TranscriptionModel,
    VisionModel,
)
from mediactl.semantic.providers.litellm_provider import LiteLLMProvider


@dataclass
class Providers:
    """Concrete model instances the pipeline depends on."""

    llm: LanguageModel
    vision: VisionModel | None
    embedding: EmbeddingModel
    transcription: TranscriptionModel | None


def _is_local_host(host: str) -> bool:
    """True for localhost, loopback IPs, and private/LAN addresses."""
    if host in ("localhost", "127.0.0.1", "::1"):
        return True
    try:
        ip = ipaddress.ip_address(host)
    except ValueError:
        # Unresolvable hostname (not an IP literal): treat as remote so the
        # gate requires explicit authorization. Safe default.
        return False
    return ip.is_loopback or ip.is_private


def _enforce_remote_gate(base_url: str, remote_authorized: bool) -> None:
    """ADR-002: non-local base_url requires explicit remote authorization."""
    host = urlparse(base_url).hostname or ""
    if _is_local_host(host):
        return
    if not remote_authorized:
        raise ConfigError(
            "Configuration error: semantic.base_url points to a remote host "
            f"({host}). Set semantic.remote_authorized: true in config.yaml to "
            "explicitly authorize sending media content off this machine."
        )


def build_providers(cfg: Config) -> Providers:
    """Build model providers from Config.

    Raises:
        ConfigError: If the semantic module is disabled, required models are
            missing, or a remote base_url lacks authorization (ADR-002).
    """
    sem = cfg.semantic
    if not sem.enabled:
        raise ConfigError(
            "Semantic module is disabled. Set semantic.enabled: true in config.yaml to use it."
        )
    if not sem.base_url:
        raise ConfigError("Configuration error: semantic.base_url is required.")
    if not sem.api_key:
        raise ConfigError("Configuration error: semantic.api_key is required.")
    if not sem.llm_model:
        raise ConfigError("Configuration error: semantic.llm_model is required.")
    if not sem.embedding_model:
        raise ConfigError("Configuration error: semantic.embedding_model is required.")

    _enforce_remote_gate(sem.base_url, sem.remote_authorized)

    provider = LiteLLMProvider(
        base_url=sem.base_url,
        api_key=sem.api_key,
        ca_bundle=sem.ca_bundle,
        llm_model=sem.llm_model,
        vision_model=sem.vision_model or None,
        embedding_model=sem.embedding_model,
        transcription_model=sem.transcription_model or None,
        dimension=sem.embedding_dimension,
    )
    return Providers(
        llm=provider,
        vision=provider if sem.vision_model else None,
        embedding=provider,
        transcription=provider if sem.transcription_model else None,
    )
