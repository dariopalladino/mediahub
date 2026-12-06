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

Tests for mediahub-mcp's db-path resolution precedence.

The MCP tool round trip itself (tool registration, real stdio transport,
lifespan-free db path plumbing, all five tools) is verified separately via a
real subprocess client during development — not re-run here, since spinning a
subprocess per test would make this suite slow and flaky for what is really
just branching logic in _resolve_db_path().
"""
from __future__ import annotations

import argparse
from pathlib import Path

import pytest

from mediactl.mcp_server import _resolve_db_path


def _args(*, config: str = "config.yaml", db_path: str | None = None) -> argparse.Namespace:
    return argparse.Namespace(config=config, db_path=db_path)


def test_db_path_flag_takes_precedence(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("MEDIACTL_DB_PATH", "/from/env.db")
    resolved = _resolve_db_path(_args(db_path="/from/flag.db"))
    assert resolved == Path("/from/flag.db")


def test_env_var_used_when_no_flag(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("MEDIACTL_DB_PATH", "/from/env.db")
    resolved = _resolve_db_path(_args())
    assert resolved == Path("/from/env.db")


def test_falls_back_to_config_file(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    monkeypatch.delenv("MEDIACTL_DB_PATH", raising=False)
    config = tmp_path / "config.yaml"
    config.write_text("local:\n  path: /media\ndatabase:\n  path: /from/config.db\nmoc:\n  output_dir: /vault\n")

    resolved = _resolve_db_path(_args(config=str(config)))
    assert resolved == Path("/from/config.db")


def test_missing_config_exits_cleanly(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    monkeypatch.delenv("MEDIACTL_DB_PATH", raising=False)
    with pytest.raises(SystemExit):
        _resolve_db_path(_args(config=str(tmp_path / "nonexistent.yaml")))
