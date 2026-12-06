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

Tests for the FastAPI dashboard backend (mediactl/webapp.py).
"""
from __future__ import annotations

from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from mediactl.config import Config, DatabaseConfig, LocalConfig
from mediactl.db.models import File, Scan
from mediactl.db.session import get_session, init_db
from mediactl.webapp import build_config_from_env, create_app, mime_for, preview_kind


def _seed(db_path: Path) -> None:
    """Create a small index with local + remote files and a scan run."""
    init_db(db_path)
    with get_session() as s:
        local = db_path.parent / "photo.jpg"
        local.write_bytes(b"\xff\xd8\xff" + b"\x00" * 50)
        s.add(
            File(
                path=str(local), filename="photo.jpg", extension="jpg", size_bytes=53,
                path_type="local", first_seen_at="2026-01-01T00:00:00Z",
                last_seen_at="2026-01-01T00:00:00Z", indexed_at="2026-01-01T00:00:00Z",
                scan_status="indexed",
            )
        )
        s.add(
            File(
                path="smb://nas.family.lan/NASDrive/vid.mp4", filename="vid.mp4", extension="mp4",
                size_bytes=1000, path_type="remote", smb_uri="smb://nas.family.lan/NASDrive/vid.mp4",
                first_seen_at="2026-01-02T00:00:00Z", last_seen_at="2026-01-02T00:00:00Z",
                indexed_at="2026-01-02T00:00:00Z", scan_status="indexed",
            )
        )
        s.add(Scan(started_at="2026-01-03T00:00:00Z", files_scanned=2, files_updated=2))
        s.commit()


@pytest.fixture
def client(tmp_path: Path) -> TestClient:
    db = tmp_path / "mediahub.db"
    _seed(db)
    return TestClient(create_app(db))


def test_preview_kind() -> None:
    assert preview_kind("jpg") == "image"
    assert preview_kind("JPG") == "image"  # case-insensitive
    assert preview_kind(".png") == "image"  # leading dot tolerated
    assert preview_kind("mp4") == "video"
    assert preview_kind("mp3") == "audio"
    assert preview_kind("pdf") == "pdf"
    assert preview_kind("docx") == "download"
    assert preview_kind(None) == "download"


def test_mime_for() -> None:
    assert mime_for("jpg") == "image/jpeg"
    assert mime_for("mp4") == "video/mp4"
    assert mime_for("pdf") == "application/pdf"


def test_health(client: TestClient) -> None:
    r = client.get("/api/health")
    assert r.status_code == 200
    assert r.json()["status"] == "ok"


def test_stats(client: TestClient) -> None:
    r = client.get("/api/stats")
    assert r.status_code == 200
    body = r.json()
    assert body["total_files"] == 2
    assert body["by_extension"]["jpg"] == 1
    assert body["by_extension"]["mp4"] == 1


def test_files_pagination_and_count(client: TestClient) -> None:
    r = client.get("/api/files", params={"per_page": 1, "sort": "size_bytes", "order": "desc"})
    assert r.status_code == 200
    body = r.json()
    assert body["total"] == 2  # count must reflect the full set, not the page
    assert len(body["items"]) == 1
    # largest first: the 1000-byte mp4
    assert body["items"][0]["extension"] == "mp4"


def test_files_search_and_filter(client: TestClient) -> None:
    assert client.get("/api/files", params={"q": "photo"}).json()["total"] == 1
    assert client.get("/api/files", params={"ext": "mp4"}).json()["total"] == 1
    assert client.get("/api/files", params={"path_type": "remote"}).json()["total"] == 1
    assert client.get("/api/files", params={"q": "nomatch"}).json()["total"] == 0


def test_file_detail(client: TestClient) -> None:
    fid = client.get("/api/files", params={"per_page": 1}).json()["items"][0]["id"]
    r = client.get(f"/api/file/{fid}")
    assert r.status_code == 200
    assert r.json()["id"] == fid


def test_file_detail_missing(client: TestClient) -> None:
    assert client.get("/api/file/9999").status_code == 404


def test_activity(client: TestClient) -> None:
    r = client.get("/api/activity")
    assert r.status_code == 200
    items = r.json()["items"]
    assert len(items) == 1
    assert items[0]["files_scanned"] == 2


def test_local_content_full(client: TestClient) -> None:
    fid = client.get("/api/files", params={"q": "photo"}).json()["items"][0]["id"]
    r = client.get(f"/api/content/{fid}")
    assert r.status_code == 200
    assert r.headers["content-type"] == "image/jpeg"
    assert len(r.content) == 53


def test_local_content_range(client: TestClient) -> None:
    fid = client.get("/api/files", params={"q": "photo"}).json()["items"][0]["id"]
    r = client.get(f"/api/content/{fid}", headers={"Range": "bytes=0-9"})
    assert r.status_code == 206
    assert len(r.content) == 10
    assert r.headers["content-range"] == "bytes 0-9/53"


def test_remote_content_refused_without_host(client: TestClient) -> None:
    """No allowed_smb_host configured -> SMB streaming is refused (deny by absence)."""
    fid = client.get("/api/files", params={"q": "vid"}).json()["items"][0]["id"]
    r = client.get(f"/api/content/{fid}")
    assert r.status_code == 403


def test_remote_content_refused_wrong_host(tmp_path: Path) -> None:
    """A row pointing at a different host than the configured one is refused."""
    db = tmp_path / "mediahub.db"
    _seed(db)
    c = TestClient(create_app(db, allowed_smb_host="other.nas"))
    fid = c.get("/api/files", params={"q": "vid"}).json()["items"][0]["id"]
    assert c.get(f"/api/content/{fid}").status_code == 403


def test_content_missing(client: TestClient) -> None:
    assert client.get("/api/content/9999").status_code == 404


class _FakeSMBHandle:
    """A seekable binary handle over an in-memory byte string.

    When ``fail_first_read`` is set, its very first read() raises a transient
    connection error (simulating the NAS dropping an idle stream mid-read); any
    later read succeeds. This lets a test exercise the re-open-and-resume path.
    """

    def __init__(self, data: bytes, fail_first_read: bool = False) -> None:
        self._data = data
        self._pos = 0
        self.fail_first_read = fail_first_read

    def seek(self, offset: int) -> None:
        self._pos = offset

    def read(self, n: int | None = -1) -> bytes:
        if self.fail_first_read:
            self.fail_first_read = False  # only the first read drops
            raise ConnectionResetError("simulated NAS connection drop")
        if n is None or n < 0:
            chunk = self._data[self._pos:]
        else:
            chunk = self._data[self._pos:self._pos + n]
        self._pos += len(chunk)
        return chunk

    def close(self) -> None:  # pragma: no cover - bookkeeping only
        pass


def test_content_retries_transient_drop(client: TestClient, monkeypatch: pytest.MonkeyPatch) -> None:
    """A mid-stream SMB connection drop re-opens the handle and resumes, so the
    full body is still served (this is what made audio playback intermittently
    fall back to 'download')."""
    import mediactl.webapp as webapp

    data = b"\xff\xd8\xff" + b"\x00" * 50  # the same 53 bytes as photo.jpg
    opens = {"n": 0}

    def fake_open(f, allowed_smb_host):
        opens["n"] += 1
        # The eager open returns a handle that drops on its first read; the
        # re-open after the drop returns a healthy one.
        return _FakeSMBHandle(data, fail_first_read=(opens["n"] == 1))

    monkeypatch.setattr(webapp, "_open_file_bytes", fake_open)
    fid = client.get("/api/files", params={"q": "photo"}).json()["items"][0]["id"]
    r = client.get(f"/api/content/{fid}")
    assert r.status_code == 200
    assert len(r.content) == 53
    # The drop forced exactly one re-open, then the stream completed.
    assert opens["n"] == 2


def test_content_range_retries_transient_drop(client: TestClient, monkeypatch: pytest.MonkeyPatch) -> None:
    """The retry path also honours a Range request: it resumes at the range's
    start offset and serves exactly the requested slice."""
    import mediactl.webapp as webapp

    data = b"\xff\xd8\xff" + b"\x00" * 50
    opens = {"n": 0}

    def fake_open(f, allowed_smb_host):
        opens["n"] += 1
        return _FakeSMBHandle(data, fail_first_read=(opens["n"] == 1))

    monkeypatch.setattr(webapp, "_open_file_bytes", fake_open)
    fid = client.get("/api/files", params={"q": "photo"}).json()["items"][0]["id"]
    r = client.get(f"/api/content/{fid}", headers={"Range": "bytes=10-29"})
    assert r.status_code == 206
    assert len(r.content) == 20
    assert r.headers["content-range"] == "bytes 10-29/53"
    assert opens["n"] == 2


def test_is_transient_stream_error() -> None:
    """Transient transport errors are retried; deterministic server-status
    errors (which carry an NtStatus) are not."""
    from smbprotocol.exceptions import (  # type: ignore[import-untyped]
        SMBConnectionClosed,
        SMBOSError,
        NtStatus,
    )

    from mediactl.webapp import _is_transient_stream_error

    # Transient: a dropped socket / closed transport.
    assert _is_transient_stream_error(ConnectionResetError("drop")) is True
    assert _is_transient_stream_error(SMBConnectionClosed()) is True
    # Deterministic: a server-status error must not be retried. SMBOSError is an
    # OSError, so this also guards the ordering (it must not be misread as a drop).
    assert _is_transient_stream_error(SMBOSError(NtStatus.STATUS_ACCESS_DENIED, "x")) is False


def test_index_fallback_without_build(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """No built frontend -> / serves a plain-text pointer, not a dead end."""
    monkeypatch.setenv("MEDIAHUB_WEB_DIST", str(tmp_path / "no-such-dist"))
    db = tmp_path / "mediahub.db"
    _seed(db)
    c = TestClient(create_app(db))
    r = c.get("/")
    assert r.status_code == 200
    assert "text/plain" in r.headers["content-type"]
    assert "npm run build" in r.text


def test_index_serves_built_frontend(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """A built frontend (index.html present) is served at / as HTML."""
    dist = tmp_path / "dist"
    dist.mkdir()
    (dist / "index.html").write_text("<!doctype html><title>MediaHub</title>")
    monkeypatch.setenv("MEDIAHUB_WEB_DIST", str(dist))
    db = tmp_path / "mediahub.db"
    _seed(db)
    c = TestClient(create_app(db))
    r = c.get("/")
    assert r.status_code == 200
    assert "text/html" in r.headers["content-type"]
    assert "MediaHub" in r.text


# --- Env-driven config (container entrypoint) ------------------------------

_ENV_KEYS = [
    "MEDIACTL_DB_PATH",
    "MEDIAHUB_SMB_HOST",
    "MEDIAHUB_SMB_SHARE",
    "MEDIACTL_SMB_USER",
    "MEDIACTL_SMB_PASS",
    "MEDIAHUB_LOCAL_PATH",
]


def _clear_env(monkeypatch: pytest.MonkeyPatch) -> None:
    for key in _ENV_KEYS:
        monkeypatch.delenv(key, raising=False)


def test_build_config_from_env_none_when_no_source(monkeypatch: pytest.MonkeyPatch) -> None:
    """No SMB host and no local path -> read-only mode (None)."""
    _clear_env(monkeypatch)
    assert build_config_from_env() is None


def test_build_config_from_env_local(monkeypatch: pytest.MonkeyPatch) -> None:
    _clear_env(monkeypatch)
    monkeypatch.setenv("MEDIAHUB_LOCAL_PATH", "/media")
    cfg = build_config_from_env()
    assert cfg is not None
    assert cfg.use_smb is False
    assert cfg.local.path == "/media"


def test_build_config_from_env_smb_wins_over_local(monkeypatch: pytest.MonkeyPatch) -> None:
    """An SMB host takes priority over a local path (mirrors Config.use_smb)."""
    _clear_env(monkeypatch)
    monkeypatch.setenv("MEDIAHUB_SMB_HOST", "nas.family.lan")
    monkeypatch.setenv("MEDIAHUB_SMB_SHARE", "NASDrive")
    monkeypatch.setenv("MEDIACTL_SMB_USER", "alice")
    monkeypatch.setenv("MEDIACTL_SMB_PASS", "s3cret")
    monkeypatch.setenv("MEDIAHUB_LOCAL_PATH", "/media")
    cfg = build_config_from_env()
    assert cfg is not None
    assert cfg.use_smb is True
    assert cfg.smb.host == "nas.family.lan"
    assert cfg.smb.share == "NASDrive"
    assert cfg.smb.username == "alice"
    assert cfg.smb.password == "s3cret"


def test_build_config_from_env_db_path(monkeypatch: pytest.MonkeyPatch) -> None:
    _clear_env(monkeypatch)
    monkeypatch.setenv("MEDIACTL_DB_PATH", "/data/custom.db")
    monkeypatch.setenv("MEDIAHUB_LOCAL_PATH", "/media")
    cfg = build_config_from_env()
    assert cfg is not None
    assert str(cfg.db_path) == "/data/custom.db"


def test_entrypoint_first_run_creates_index(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """The container entrypoint (main()) must work on an empty volume.

    It calls init_db() before create_app(), so a first-ever run with no DB file
    present creates the index and serves — rather than crashing in readonly_engine.
    """
    _clear_env(monkeypatch)
    db = tmp_path / "mediahub.db"  # does not exist yet (empty volume)
    assert not db.exists()

    monkeypatch.setenv("MEDIACTL_DB_PATH", str(db))
    monkeypatch.setenv("MEDIAHUB_LOCAL_PATH", str(tmp_path / "media"))

    cfg = build_config_from_env()
    init_db(db)  # what main() does on first run
    assert db.exists()

    app = create_app(db, allowed_smb_host=(cfg.smb.host or None) if cfg else None, cfg=cfg)
    c = TestClient(app)
    assert c.get("/api/health").status_code == 200
    assert c.get("/api/stats").json()["total_files"] == 0


# --- Duplicate counts, the /duplicates endpoint, and index-only delete ------

def _seed_dupes(db_path: Path) -> None:
    """Three files sharing one content hash (a duplicate group of 3) plus a unique file."""
    init_db(db_path)
    sha = "a" * 64
    with get_session() as s:
        for i, name in enumerate(["a.jpg", "b.jpg", "c.jpg"]):
            ts = f"2026-01-0{i + 1}T00:00:00Z"
            s.add(
                File(
                    path=f"/media/{name}", filename=name, extension="jpg", size_bytes=100 + i,
                    path_type="local", sha256=sha, scan_status="indexed",
                    first_seen_at=ts, last_seen_at=ts, indexed_at=ts,
                )
            )
        s.add(
            File(
                path="/media/unique.png", filename="unique.png", extension="png", size_bytes=9,
                path_type="local", sha256="b" * 64, scan_status="indexed",
                first_seen_at="2026-01-04T00:00:00Z", last_seen_at="2026-01-04T00:00:00Z",
                indexed_at="2026-01-04T00:00:00Z",
            )
        )
        s.commit()


@pytest.fixture
def dup_client(tmp_path: Path) -> TestClient:
    db = tmp_path / "mediahub.db"
    _seed_dupes(db)
    return TestClient(create_app(db))


def test_files_carry_duplicate_count(dup_client: TestClient) -> None:
    body = dup_client.get("/api/files", params={"per_page": 50}).json()
    by_name = {it["filename"]: it["duplicate_count"] for it in body["items"]}
    # Each of the three same-hash files reports 2 (the other two in its group).
    assert by_name["a.jpg"] == 2
    assert by_name["b.jpg"] == 2
    assert by_name["c.jpg"] == 2
    # The unique file reports 0.
    assert by_name["unique.png"] == 0


def test_file_detail_duplicate_count(dup_client: TestClient) -> None:
    fid = dup_client.get("/api/files", params={"q": "a.jpg"}).json()["items"][0]["id"]
    body = dup_client.get(f"/api/file/{fid}").json()
    assert body["duplicate_count"] == 2


def test_file_duplicates_endpoint(dup_client: TestClient) -> None:
    fid = dup_client.get("/api/files", params={"q": "a.jpg"}).json()["items"][0]["id"]
    body = dup_client.get(f"/api/file/{fid}/duplicates").json()
    names = sorted(it["filename"] for it in body["items"])
    # The other two group members — not the file itself.
    assert names == ["b.jpg", "c.jpg"]


def test_file_duplicates_unique_is_empty(dup_client: TestClient) -> None:
    fid = dup_client.get("/api/files", params={"q": "unique"}).json()["items"][0]["id"]
    assert dup_client.get(f"/api/file/{fid}/duplicates").json()["items"] == []


def test_file_duplicates_missing(dup_client: TestClient) -> None:
    assert dup_client.get("/api/file/9999/duplicates").status_code == 404


def _cfg_for(db_path: Path) -> Config:
    return Config(database=DatabaseConfig(path=str(db_path)), local=LocalConfig(path="/media"))


def test_delete_disabled_without_token(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """Fail-closed: no MEDIAHUB_API_TOKEN set -> delete is 503 even with a cfg."""
    monkeypatch.delenv("MEDIAHUB_API_TOKEN", raising=False)
    db = tmp_path / "mediahub.db"
    _seed_dupes(db)
    c = TestClient(create_app(db, cfg=_cfg_for(db)))
    fid = c.get("/api/files", params={"q": "a.jpg"}).json()["items"][0]["id"]
    assert c.delete(f"/api/file/{fid}").status_code == 503


def test_delete_wrong_token(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("MEDIAHUB_API_TOKEN", "right-token")
    db = tmp_path / "mediahub.db"
    _seed_dupes(db)
    c = TestClient(create_app(db, cfg=_cfg_for(db)))
    fid = c.get("/api/files", params={"q": "a.jpg"}).json()["items"][0]["id"]
    r = c.delete(f"/api/file/{fid}", headers={"Authorization": "Bearer wrong"})
    assert r.status_code == 401


def test_delete_success_removes_index_entry(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """A valid token deletes the file (idempotently — these seeded paths don't
    exist on disk) and its index record: the row is gone, siblings remain, and a
    later detail lookup 404s."""
    monkeypatch.setenv("MEDIAHUB_API_TOKEN", "right-token")
    db = tmp_path / "mediahub.db"
    _seed_dupes(db)
    c = TestClient(create_app(db, cfg=_cfg_for(db)))
    headers = {"Authorization": "Bearer right-token"}

    fid = c.get("/api/files", params={"q": "a.jpg"}).json()["items"][0]["id"]
    r = c.delete(f"/api/file/{fid}", headers=headers)
    assert r.status_code == 200
    assert r.json() == {"deleted": True, "id": fid}

    # The deleted row is gone; the other two group members survive.
    remaining = c.get("/api/files", params={"per_page": 50}).json()["items"]
    names = sorted(it["filename"] for it in remaining)
    assert "a.jpg" not in names
    assert set(names) == {"b.jpg", "c.jpg", "unique.png"}

    # The group shrank: b.jpg now has 1 duplicate (c.jpg), not 2.
    by_name = {it["filename"]: it["duplicate_count"] for it in remaining}
    assert by_name["b.jpg"] == 1

    # Detail on the deleted id now 404s.
    assert c.get(f"/api/file/{fid}").status_code == 404


def test_delete_removes_file_from_disk(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """Destructive delete actually removes the file from its original location."""
    monkeypatch.setenv("MEDIAHUB_API_TOKEN", "right-token")
    db = tmp_path / "mediahub.db"
    media = tmp_path / "media"
    media.mkdir()
    real = media / "photo.jpg"
    real.write_bytes(b"\xff\xd8\xff" + b"\x00" * 20)

    init_db(db)
    with get_session() as s:
        ts = "2026-01-01T00:00:00Z"
        s.add(
            File(
                path=str(real), filename="photo.jpg", extension="jpg", size_bytes=23,
                path_type="local", scan_status="indexed",
                first_seen_at=ts, last_seen_at=ts, indexed_at=ts,
            )
        )
        s.commit()

    c = TestClient(create_app(db, cfg=_cfg_for(db)))
    headers = {"Authorization": "Bearer right-token"}
    fid = c.get("/api/files", params={"q": "photo"}).json()["items"][0]["id"]

    assert real.exists()
    r = c.delete(f"/api/file/{fid}", headers=headers)
    assert r.status_code == 200

    # The real file is gone from disk, and the index row too.
    assert not real.exists()
    assert c.get(f"/api/file/{fid}").status_code == 404


def test_delete_idempotent_when_file_already_gone(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """Deleting an index entry whose file has already vanished from disk still succeeds."""
    monkeypatch.setenv("MEDIAHUB_API_TOKEN", "right-token")
    db = tmp_path / "mediahub.db"
    init_db(db)
    with get_session() as s:
        ts = "2026-01-01T00:00:00Z"
        s.add(
            File(
                path=str(tmp_path / "media" / "gone.jpg"), filename="gone.jpg", extension="jpg",
                size_bytes=5, path_type="local", scan_status="indexed",
                first_seen_at=ts, last_seen_at=ts, indexed_at=ts,
            )
        )
        s.commit()

    c = TestClient(create_app(db, cfg=_cfg_for(db)))
    headers = {"Authorization": "Bearer right-token"}
    fid = c.get("/api/files", params={"q": "gone"}).json()["items"][0]["id"]
    assert c.delete(f"/api/file/{fid}", headers=headers).status_code == 200
    assert c.get(f"/api/file/{fid}").status_code == 404


def _seed_dupes_with_canonical(db_path: Path) -> dict[str, int]:
    """A duplicate group with an explicit canonical (a.jpg) and two dups, plus a
    unique file. Returns {filename: id}."""
    init_db(db_path)
    sha = "a" * 64
    ids: dict[str, int] = {}
    with get_session() as s:
        rows = []
        for i, name in enumerate(["a.jpg", "b.jpg", "c.jpg"]):
            ts = f"2026-01-0{i + 1}T00:00:00Z"
            rows.append(
                File(
                    path=f"/media/{name}", filename=name, extension="jpg", size_bytes=100 + i,
                    path_type="local", sha256=sha, scan_status="indexed",
                    first_seen_at=ts, last_seen_at=ts, indexed_at=ts,
                )
            )
        for r in rows:
            s.add(r)
        s.flush()  # assign ids
        a, b, c = rows[0], rows[1], rows[2]
        # a.jpg is the canonical; b and c point at it.
        a.is_duplicate = 0
        a.canonical_file_id = None
        b.is_duplicate = 1
        b.canonical_file_id = a.id
        c.is_duplicate = 1
        c.canonical_file_id = a.id
        s.add(
            File(
                path="/media/unique.png", filename="unique.png", extension="png", size_bytes=9,
                path_type="local", sha256="b" * 64, scan_status="indexed",
                first_seen_at="2026-01-04T00:00:00Z", last_seen_at="2026-01-04T00:00:00Z",
                indexed_at="2026-01-04T00:00:00Z",
            )
        )
        s.commit()
        ids = {r.filename: r.id for r in rows}
    return ids


def test_delete_canonical_promotes_next_in_line(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """Deleting the canonical of a duplicate group promotes the next in-line copy."""
    monkeypatch.setenv("MEDIAHUB_API_TOKEN", "right-token")
    db = tmp_path / "mediahub.db"
    ids = _seed_dupes_with_canonical(db)
    c = TestClient(create_app(db, cfg=_cfg_for(db)))
    headers = {"Authorization": "Bearer right-token"}

    # Delete the canonical (a.jpg). b.jpg should be promoted (oldest surviving by
    # created_at tie-break -> all None, so lexicographic path: b.jpg < c.jpg).
    r = c.delete(f"/api/file/{ids['a.jpg']}", headers=headers)
    assert r.status_code == 200

    remaining = {it["filename"]: it for it in c.get("/api/files", params={"per_page": 50}).json()["items"]}
    assert set(remaining) == {"b.jpg", "c.jpg", "unique.png"}

    # b.jpg is now the canonical (not a duplicate); c.jpg points at it.
    assert remaining["b.jpg"]["is_duplicate"] is False
    assert remaining["c.jpg"]["is_duplicate"] is True

    # c.jpg's canonical_path resolves to b.jpg.
    c_detail = c.get(f"/api/file/{ids['c.jpg']}").json()
    assert c_detail["canonical_path"] == "/media/b.jpg"

    # The group still reports 1 duplicate each (b and c share a hash).
    assert remaining["b.jpg"]["duplicate_count"] == 1
    assert remaining["c.jpg"]["duplicate_count"] == 1


def test_delete_non_canonical_keeps_existing_canonical(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """Deleting a duplicate (not the canonical) leaves the existing canonical in place."""
    monkeypatch.setenv("MEDIAHUB_API_TOKEN", "right-token")
    db = tmp_path / "mediahub.db"
    ids = _seed_dupes_with_canonical(db)
    c = TestClient(create_app(db, cfg=_cfg_for(db)))
    headers = {"Authorization": "Bearer right-token"}

    # Delete b.jpg (a dup). a.jpg stays canonical; c.jpg still points at it.
    r = c.delete(f"/api/file/{ids['b.jpg']}", headers=headers)
    assert r.status_code == 200

    remaining = {it["filename"]: it for it in c.get("/api/files", params={"per_page": 50}).json()["items"]}
    assert set(remaining) == {"a.jpg", "c.jpg", "unique.png"}
    assert remaining["a.jpg"]["is_duplicate"] is False
    assert remaining["c.jpg"]["is_duplicate"] is True

    c_detail = c.get(f"/api/file/{ids['c.jpg']}").json()
    assert c_detail["canonical_path"] == "/media/a.jpg"


def test_delete_preview_canonical_names_promoted(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """Previewing the canonical reports is_canonical and names the copy that would be promoted."""
    monkeypatch.setenv("MEDIAHUB_API_TOKEN", "right-token")
    db = tmp_path / "mediahub.db"
    ids = _seed_dupes_with_canonical(db)
    c = TestClient(create_app(db, cfg=_cfg_for(db)))
    headers = {"Authorization": "Bearer right-token"}

    r = c.get(f"/api/file/{ids['a.jpg']}/delete-preview", headers=headers)
    assert r.status_code == 200
    body = r.json()
    # a.jpg is the canonical with two surviving copies -> promotion happens.
    assert body["is_canonical"] is True
    assert body["remaining"] == 2
    # b.jpg is promoted (oldest surviving; created_at all None -> lexicographic path).
    assert body["promoted"] is not None
    assert body["promoted"]["filename"] == "b.jpg"
    assert body["promoted"]["path"] == "/media/b.jpg"


def test_delete_preview_non_canonical_no_promotion(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """Previewing a duplicate (not the canonical) reports no promotion, just remaining copies."""
    monkeypatch.setenv("MEDIAHUB_API_TOKEN", "right-token")
    db = tmp_path / "mediahub.db"
    ids = _seed_dupes_with_canonical(db)
    c = TestClient(create_app(db, cfg=_cfg_for(db)))
    headers = {"Authorization": "Bearer right-token"}

    r = c.get(f"/api/file/{ids['b.jpg']}/delete-preview", headers=headers)
    assert r.status_code == 200
    body = r.json()
    # b.jpg is a dup; deleting it leaves the existing canonical, so no promotion.
    assert body["is_canonical"] is False
    assert body["promoted"] is None
    assert body["remaining"] == 2


def test_delete_preview_unique(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """Previewing a unique file reports no promotion and zero remaining copies."""
    monkeypatch.setenv("MEDIAHUB_API_TOKEN", "right-token")
    db = tmp_path / "mediahub.db"
    ids = _seed_dupes_with_canonical(db)
    c = TestClient(create_app(db, cfg=_cfg_for(db)))
    headers = {"Authorization": "Bearer right-token"}

    unique_id = c.get("/api/files", params={"q": "unique.png"}).json()["items"][0]["id"]
    r = c.get(f"/api/file/{unique_id}/delete-preview", headers=headers)
    assert r.status_code == 200
    body = r.json()
    assert body["is_canonical"] is False
    assert body["promoted"] is None
    assert body["remaining"] == 0


def test_delete_preview_requires_token(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """The preview is token-protected like the delete itself (fail-closed)."""
    db = tmp_path / "mediahub.db"
    ids = _seed_dupes_with_canonical(db)

    # No token configured -> 503.
    monkeypatch.delenv("MEDIAHUB_API_TOKEN", raising=False)
    c = TestClient(create_app(db, cfg=_cfg_for(db)))
    assert c.get(f"/api/file/{ids['a.jpg']}/delete-preview").status_code == 503

    # Wrong token -> 401.
    monkeypatch.setenv("MEDIAHUB_API_TOKEN", "right-token")
    c = TestClient(create_app(db, cfg=_cfg_for(db)))
    r = c.get(f"/api/file/{ids['a.jpg']}/delete-preview", headers={"Authorization": "Bearer wrong"})
    assert r.status_code == 401


def test_delete_preview_missing(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """Previewing an unknown id 404s."""
    monkeypatch.setenv("MEDIAHUB_API_TOKEN", "right-token")
    db = tmp_path / "mediahub.db"
    _seed_dupes_with_canonical(db)
    c = TestClient(create_app(db, cfg=_cfg_for(db)))
    headers = {"Authorization": "Bearer right-token"}
    assert c.get("/api/file/9999/delete-preview", headers=headers).status_code == 404


def test_delete_smb_refused_wrong_host(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """An SMB file on a host other than the configured one is refused (403) and its
    index row survives — deny by absence, mirroring content streaming."""
    monkeypatch.setenv("MEDIAHUB_API_TOKEN", "right-token")
    db = tmp_path / "mediahub.db"
    init_db(db)
    with get_session() as s:
        ts = "2026-01-02T00:00:00Z"
        s.add(
            File(
                path="smb://other.nas/NASDrive/vid.mp4", filename="vid.mp4", extension="mp4",
                size_bytes=1000, path_type="remote", smb_uri="smb://other.nas/NASDrive/vid.mp4",
                first_seen_at=ts, last_seen_at=ts, indexed_at=ts, scan_status="indexed",
            )
        )
        s.commit()

    # Configured NAS is a different host than the row points at.
    cfg = _cfg_for(db)
    c = TestClient(create_app(db, allowed_smb_host="nas.family.lan", cfg=cfg))
    headers = {"Authorization": "Bearer right-token"}
    fid = c.get("/api/files", params={"q": "vid"}).json()["items"][0]["id"]

    r = c.delete(f"/api/file/{fid}", headers=headers)
    assert r.status_code == 403

    # Rollback: the index row is still present.
    assert c.get(f"/api/file/{fid}").status_code == 200


def test_delete_smb_refused_no_host(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """No configured SMB host at all -> an SMB file's delete is refused (403)."""
    monkeypatch.setenv("MEDIAHUB_API_TOKEN", "right-token")
    db = tmp_path / "mediahub.db"
    init_db(db)
    with get_session() as s:
        ts = "2026-01-02T00:00:00Z"
        s.add(
            File(
                path="smb://nas.family.lan/NASDrive/vid.mp4", filename="vid.mp4", extension="mp4",
                size_bytes=1000, path_type="remote", smb_uri="smb://nas.family.lan/NASDrive/vid.mp4",
                first_seen_at=ts, last_seen_at=ts, indexed_at=ts, scan_status="indexed",
            )
        )
        s.commit()

    c = TestClient(create_app(db, cfg=_cfg_for(db)))  # no allowed_smb_host
    headers = {"Authorization": "Bearer right-token"}
    fid = c.get("/api/files", params={"q": "vid"}).json()["items"][0]["id"]
    assert c.delete(f"/api/file/{fid}", headers=headers).status_code == 403
    assert c.get(f"/api/file/{fid}").status_code == 200


def test_delete_rollback_on_storage_failure(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """If the on-disk delete fails with a real I/O error, the index row is NOT
    dropped (the staged changes roll back) and a 502 is returned."""
    monkeypatch.setenv("MEDIAHUB_API_TOKEN", "right-token")
    db = tmp_path / "mediahub.db"

    # A directory at the file's path: Path.unlink() raises IsADirectoryError
    # (an OSError, not FileNotFoundError) -> a genuine storage failure.
    media = tmp_path / "media"
    (media / "stuck.jpg").mkdir(parents=True)

    init_db(db)
    with get_session() as s:
        ts = "2026-01-01T00:00:00Z"
        s.add(
            File(
                path=str(media / "stuck.jpg"), filename="stuck.jpg", extension="jpg",
                size_bytes=5, path_type="local", scan_status="indexed",
                first_seen_at=ts, last_seen_at=ts, indexed_at=ts,
            )
        )
        s.commit()

    c = TestClient(create_app(db, cfg=_cfg_for(db)))
    headers = {"Authorization": "Bearer right-token"}
    fid = c.get("/api/files", params={"q": "stuck"}).json()["items"][0]["id"]

    r = c.delete(f"/api/file/{fid}", headers=headers)
    assert r.status_code == 502

    # Rollback: the index row survived the failed storage delete.
    assert c.get(f"/api/file/{fid}").status_code == 200


def test_delete_missing_id(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("MEDIAHUB_API_TOKEN", "right-token")
    db = tmp_path / "mediahub.db"
    _seed_dupes(db)
    c = TestClient(create_app(db, cfg=_cfg_for(db)))
    r = c.delete("/api/file/9999", headers={"Authorization": "Bearer right-token"})
    assert r.status_code == 404


def test_delete_unavailable_without_cfg(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """No cfg (pure read-only deployment) -> delete is 503 even with a valid token."""
    monkeypatch.setenv("MEDIAHUB_API_TOKEN", "right-token")
    db = tmp_path / "mediahub.db"
    _seed_dupes(db)
    c = TestClient(create_app(db))  # no cfg -> read-only surface only
    fid = c.get("/api/files", params={"q": "a.jpg"}).json()["items"][0]["id"]
    r = c.delete(f"/api/file/{fid}", headers={"Authorization": "Bearer right-token"})
    assert r.status_code == 503
