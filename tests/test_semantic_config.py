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

Config parsing for the phase-03 retrieval knobs (top_k, similarity_threshold)."""
from __future__ import annotations

from pathlib import Path

import yaml

from mediactl.config import load_config


def _minimal_config(tmp_path, extra: dict | None = None) -> Path:
    """load_config requires the file to exist and local.path + moc.output_dir."""
    raw: dict = {
        "local": {"path": str(tmp_path)},
        "moc": {"output_dir": str(tmp_path / "vault")},
    }
    if extra:
        raw.update(extra)
    p = tmp_path / "config.yaml"
    p.write_text(yaml.safe_dump(raw))
    return p


def test_semantic_defaults(tmp_path):
    cfg = load_config(_minimal_config(tmp_path))  # no semantic section -> defaults
    assert cfg.semantic.top_k == 10
    assert cfg.semantic.similarity_threshold == 0.5


def test_semantic_retrieval_knobs_parsed(tmp_path):
    p = _minimal_config(
        tmp_path, {"semantic": {"top_k": 25, "similarity_threshold": 0.7}}
    )
    cfg = load_config(p)
    assert cfg.semantic.top_k == 25
    assert cfg.semantic.similarity_threshold == 0.7
