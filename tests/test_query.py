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

Tests for read-only index query helpers."""
from __future__ import annotations

import json
from pathlib import Path

import pytest

from mediactl.db.models import File, FileTag, Tag
from mediactl.db.session import get_session, init_db
from mediactl.query import (
    file_to_dict,
    find_duplicates,
    find_files,
    get_file_by_path,
    get_stats,
    list_directory,
)


def _mk(path: str, **overrides) -> File:
    defaults = dict(
        filename=Path(path).name,
        extension=Path(path).suffix.lstrip(".").lower(),
        first_seen_at="2023-01-01T00:00:00+00:00",
        last_seen_at="2023-01-01T00:00:00+00:00",
        indexed_at="2023-01-01T00:00:00+00:00",
        created_at="2023-01-01T00:00:00+00:00",
        scan_status="indexed",
    )
    defaults.update(overrides)
    return File(path=path, **defaults)


@pytest.fixture
def db_with_files(tmp_path: Path):
    db = tmp_path / "query_test.db"
    init_db(db)

    with get_session() as session:
        canonical = _mk(
            "/media/photos/2023/vacation.jpg", size_bytes=1000, sha256="shared",
            extra_metadata=json.dumps({"width": 4000, "height": 3000}),
        )
        session.add(canonical)
        session.commit()
        session.refresh(canonical)

        dup = _mk(
            "/media/photos/2023/vacation_copy.jpg", size_bytes=1000, sha256="shared",
            is_duplicate=1, canonical_file_id=canonical.id,
        )
        other = _mk("/media/videos/clip.mp4", size_bytes=5000)
        nested = _mk("/media/photos/2023/subalbum/deep.jpg", size_bytes=200)

        tag = Tag(name="vacation")
        session.add_all([dup, other, nested, tag])
        session.commit()
        session.refresh(tag)
        session.add(FileTag(file_id=canonical.id, tag_id=tag.id))
        session.commit()

    return db


def test_find_files_matches_filename_and_path(db_with_files: Path) -> None:
    with get_session() as session:
        results = find_files(session, "vacation")
    paths = {f.path for f in results}
    assert paths == {"/media/photos/2023/vacation.jpg", "/media/photos/2023/vacation_copy.jpg"}


def test_get_file_by_path_exact_match(db_with_files: Path) -> None:
    with get_session() as session:
        f = get_file_by_path(session, "/media/videos/clip.mp4")
    assert f is not None
    assert f.filename == "clip.mp4"

    with get_session() as session:
        assert get_file_by_path(session, "/does/not/exist.jpg") is None


def test_list_directory_non_recursive_excludes_nested(db_with_files: Path) -> None:
    with get_session() as session:
        results = list_directory(session, "/media/photos/2023", recursive=False)
    paths = {f.path for f in results}
    assert paths == {"/media/photos/2023/vacation.jpg", "/media/photos/2023/vacation_copy.jpg"}


def test_list_directory_recursive_includes_nested(db_with_files: Path) -> None:
    with get_session() as session:
        results = list_directory(session, "/media/photos/2023", recursive=True)
    paths = {f.path for f in results}
    assert paths == {
        "/media/photos/2023/vacation.jpg",
        "/media/photos/2023/vacation_copy.jpg",
        "/media/photos/2023/subalbum/deep.jpg",
    }


def test_find_duplicates_returns_full_group(db_with_files: Path) -> None:
    with get_session() as session:
        dups = find_duplicates(session, "/media/photos/2023/vacation_copy.jpg")
    paths = {f.path for f in dups}
    assert paths == {"/media/photos/2023/vacation.jpg", "/media/photos/2023/vacation_copy.jpg"}


def test_find_duplicates_empty_for_unique_file(db_with_files: Path) -> None:
    with get_session() as session:
        dups = find_duplicates(session, "/media/videos/clip.mp4")
    assert dups == []


def test_file_to_dict_includes_metadata_tags_and_canonical(db_with_files: Path) -> None:
    with get_session() as session:
        canonical = get_file_by_path(session, "/media/photos/2023/vacation.jpg")
        assert canonical is not None
        data = file_to_dict(session, canonical)
        dup_file = get_file_by_path(session, "/media/photos/2023/vacation_copy.jpg")
        assert dup_file is not None
        dup_data = file_to_dict(session, dup_file)

    assert data["metadata"] == {"width": 4000, "height": 3000}
    assert data["tags"] == ["vacation"]
    assert "canonical_path" not in data  # canonical file has no canonical of its own

    assert dup_data["is_duplicate"] is True
    assert dup_data["canonical_path"] == "/media/photos/2023/vacation.jpg"


def test_get_stats_aggregates_correctly(db_with_files: Path) -> None:
    with get_session() as session:
        stats = get_stats(session)

    assert stats.total_files == 4
    assert stats.total_size_bytes == 1000 + 1000 + 5000 + 200
    assert stats.duplicate_files == 1
    assert stats.duplicate_size_bytes == 1000
    assert stats.by_extension == {"jpg": 3, "mp4": 1}
