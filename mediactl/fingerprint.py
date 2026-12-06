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

Content-based file fingerprinting.

Strategy (per spec):
1. Group files by size (fast pre-filter)
2. Partial hash first 4 MB (MD5)
3. Full SHA256 only when partial hash matches

Streaming hashing — never loads full file into memory.
"""
from __future__ import annotations

import hashlib
from pathlib import Path
from typing import IO

PARTIAL_HASH_BYTES = 4 * 1024 * 1024  # 4 MB
# 8 MiB read chunks. Matters most over SMB: each .read() is one SMB2 Read
# request/response round trip, and on a high-latency link the per-request
# overhead — not bandwidth — dominates. smbclient clamps the actual request to
# the server's negotiated max_read_size, so this is an upper bound rather than
# a promise — asking for more than the server allows costs nothing.
#
# Measured against the Synology (SMB 3.1.1, max_read_size 8 MiB, ~4 ms RTT):
#     64 KiB ->  9.2 MB/s     1 MiB -> 44.8 MB/s     8 MiB -> 75.6 MB/s
#
# Pair this with buffering=0 on smbclient.open_file(): the default (-1) wraps
# the handle in a 64 KiB BufferedReader, which only gets bypassed because our
# requests are larger than it.
CHUNK_SIZE = 8 * 1024 * 1024


def _hash_stream(stream: IO[bytes], algo: str, max_bytes: int = -1) -> str:
    """Hash a readable binary stream.

    Args:
        stream: Open binary stream (file or SMB stream).
        algo: Hash algorithm name ('md5' or 'sha256').
        max_bytes: Maximum bytes to read. -1 = read all.

    Returns:
        Hex digest string.
    """
    h = hashlib.new(algo)
    read = 0
    while True:
        if max_bytes >= 0:
            remaining = max_bytes - read
            if remaining <= 0:
                break
            chunk_size = min(CHUNK_SIZE, remaining)
        else:
            chunk_size = CHUNK_SIZE

        chunk = stream.read(chunk_size)
        if not chunk:
            break
        h.update(chunk)
        read += len(chunk)
    return h.hexdigest()


def hash_stream_partial(stream: IO[bytes]) -> str:
    """Compute MD5 of the first PARTIAL_HASH_BYTES of a binary stream.

    The cheap middle stage of the dedupe funnel. A file that is unique in
    (size_bytes, partial_md5) cannot have a duplicate, so it never needs to be
    read in full — which over SMB is the difference between reading 4 MB and
    reading the entire share.

    Args:
        stream: Open binary stream (local file or SMB stream).

    Returns:
        MD5 hex digest of the first 4 MB.
    """
    return _hash_stream(stream, "md5", max_bytes=PARTIAL_HASH_BYTES)


def hash_file_partial(path: Path) -> str:
    """Compute MD5 of first 4 MB of file.

    Args:
        path: Local file path.

    Returns:
        MD5 hex digest of first 4 MB.
    """
    with path.open("rb") as f:
        return _hash_stream(f, "md5", max_bytes=PARTIAL_HASH_BYTES)


def hash_file_full(path: Path) -> tuple[str, str]:
    """Compute both MD5 and SHA256 of entire file.

    Args:
        path: Local file path.

    Returns:
        Tuple of (md5_hex, sha256_hex).
    """
    md5 = hashlib.md5()
    sha256 = hashlib.sha256()
    with path.open("rb") as f:
        while chunk := f.read(CHUNK_SIZE):
            md5.update(chunk)
            sha256.update(chunk)
    return md5.hexdigest(), sha256.hexdigest()


def hash_stream_full(stream: IO[bytes]) -> tuple[str, str]:
    """Compute MD5 + SHA256 from a binary stream (e.g. SMB).

    Args:
        stream: Open binary stream.

    Returns:
        Tuple of (md5_hex, sha256_hex).
    """
    md5 = hashlib.md5()
    sha256 = hashlib.sha256()
    while chunk := stream.read(CHUNK_SIZE):
        md5.update(chunk)
        sha256.update(chunk)
    return md5.hexdigest(), sha256.hexdigest()
