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

Tests for database initialization behavior."""
from __future__ import annotations

import sqlite3
from pathlib import Path

from mediactl.db.session import init_db


def test_init_db_creates_scans_table(tmp_path: Path) -> None:
    """init_db creates the scans table required by scan command."""
    db_path = tmp_path / "init.db"
    init_db(db_path)

    conn = sqlite3.connect(db_path)
    try:
        rows = conn.execute(
            "SELECT name FROM sqlite_master WHERE type='table' AND name='scans'"
        ).fetchall()
    finally:
        conn.close()

    assert rows == [("scans",)]


def test_init_db_backfills_path_type_from_smb_uri(tmp_path: Path) -> None:
    """A DB created before path_type existed gets the column added and
    backfilled from smb_uri on the next init_db(), without touching any
    other stored value."""
    db_path = tmp_path / "legacy.db"

    # Build a pre-migration files table by hand (no path_type column), with
    # one local row and one SMB row, mirroring what a real pre-upgrade DB
    # would contain.
    conn = sqlite3.connect(db_path)
    try:
        conn.execute(
            """
            CREATE TABLE files (
                id INTEGER PRIMARY KEY,
                path TEXT UNIQUE NOT NULL,
                smb_uri TEXT,
                filename TEXT NOT NULL,
                first_seen_at TEXT NOT NULL,
                last_seen_at TEXT NOT NULL,
                indexed_at TEXT NOT NULL,
                scan_status TEXT
            )
            """
        )
        conn.execute(
            "INSERT INTO files (path, smb_uri, filename, first_seen_at, last_seen_at, indexed_at, scan_status) "
            "VALUES ('/local/a.jpg', NULL, 'a.jpg', 't', 't', 't', 'indexed')"
        )
        conn.execute(
            "INSERT INTO files (path, smb_uri, filename, first_seen_at, last_seen_at, indexed_at, scan_status) "
            "VALUES ('smb://host/share/b.jpg', 'smb://host/share/b.jpg', 'b.jpg', 't', 't', 't', 'indexed')"
        )
        conn.commit()
    finally:
        conn.close()

    init_db(db_path)

    conn = sqlite3.connect(db_path)
    try:
        rows = dict(
            conn.execute("SELECT path, path_type FROM files ORDER BY path").fetchall()
        )
    finally:
        conn.close()

    assert rows == {
        "/local/a.jpg": "local",
        "smb://host/share/b.jpg": "remote",
    }
