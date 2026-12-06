"""Throwaway SMB diagnostic for mediahub. Delete when done.

Usage:  uv run python smb_probe.py [smb://host/share/path/to/big/file]
"""
from __future__ import annotations
import hashlib, os, socket, sys, time

import smbclient
from smbclient import _pool as smb_pool

import yaml

CFG = yaml.safe_load(open("config.yaml"))
HOST = CFG["smb"]["host"]
SHARE = CFG["smb"]["share"]
USER = os.environ.get("MEDIACTL_SMB_USER") or CFG["smb"].get("username") or None
PASS = os.environ.get("MEDIACTL_SMB_PASS") or CFG["smb"].get("password") or None

if not PASS:
    sys.exit("Set MEDIACTL_SMB_PASS in the environment first.")

print("=" * 70)
t = time.perf_counter()
try:
    ip = socket.gethostbyname(HOST)
    print(f"DNS  {HOST} -> {ip}   ({(time.perf_counter()-t)*1000:.1f} ms)")
except Exception as e:
    sys.exit(f"DNS resolution of {HOST} failed: {e}")

t = time.perf_counter()
smbclient.register_session(HOST, username=USER, password=PASS)
print(f"AUTH register_session: {(time.perf_counter()-t)*1000:.1f} ms")

conn = list(smb_pool._SMB_CONNECTIONS.values())[0]
print(f"""
NEGOTIATED SESSION
  dialect            0x{conn.dialect:04x}
  signing required   {conn.require_signing}
  encrypt_data       {getattr(conn, 'encrypt_data', 'n/a')}
  max_read_size      {conn.max_read_size:,} bytes
  max_write_size     {conn.max_write_size:,} bytes
  multi-credit       {conn.supports_multi_credit}
  credits available  {conn.sequence_window['high'] - conn.sequence_window['low']}
""")

# ---- pick a file -----------------------------------------------------------
if len(sys.argv) > 1:
    uri = sys.argv[1]
    _, rest = uri.split("://", 1)
    h, sh, sub = rest.split("/", 2)
    target = f"\\\\{h}\\{sh}\\" + sub.replace("/", "\\")
else:
    root = f"\\\\{HOST}\\{SHARE}"
    target = None
    print(f"No file given; hunting for one >20 MB under {root} ...")
    for dirpath, _dirs, files in smbclient.walk(root):
        for name in files:
            p = dirpath.rstrip("\\") + "\\" + name
            try:
                if smbclient.stat(p).st_size > 20 * 1024 * 1024:
                    target = p
                    break
            except Exception:
                continue
        if target:
            break
    if not target:
        sys.exit("No file >20 MB found. Pass one explicitly as an argument.")

size = smbclient.stat(target).st_size
print(f"TARGET {target}  ({size/1024/1024:.1f} MB)\n")

CAP = 32 * 1024 * 1024   # never pull more than 32 MB per trial
BUDGET = 20.0            # ...and never spend more than 20 s on one trial


def trial(label, chunk, buffering):
    want = min(size, CAP)
    got = 0
    lat = []
    t0 = time.perf_counter()
    with smbclient.open_file(target, mode="rb", buffering=buffering) as f:
        while got < want:
            a = time.perf_counter()
            b = f.read(min(chunk, want - got))
            lat.append(time.perf_counter() - a)
            if not b:
                break
            got += len(b)
            if time.perf_counter() - t0 > BUDGET:
                break
    dt = time.perf_counter() - t0
    lat.sort()
    mbs = got / dt / 1024 / 1024
    print(f"{label:<34} {mbs:8.2f} MB/s   read={got/1024/1024:6.1f}MB  "
          f"reqs={len(lat):5d}  median={lat[len(lat)//2]*1000:7.1f} ms  "
          f"max={lat[-1]*1000:7.1f} ms")
    return mbs


print(f"{'READ TRIAL':<34} {'THROUGHPUT':>10}")
print("-" * 70)
trial("64 KiB chunks, buffered",      64 * 1024,       -1)
trial("1 MiB chunks, buffered (app)", 1024 * 1024,     -1)
trial("1 MiB chunks, unbuffered",     1024 * 1024,      0)
trial("8 MiB chunks, unbuffered",     8 * 1024 * 1024,  0)

# ---- how fast is the hashing itself? --------------------------------------
buf = os.urandom(8 * 1024 * 1024)
t0 = time.perf_counter()
m, s = hashlib.md5(), hashlib.sha256()
for _ in range(8):
    m.update(buf); s.update(buf)
dt = time.perf_counter() - t0
print("-" * 70)
print(f"{'local md5+sha256 (CPU only)':<34} {64/dt:8.2f} MB/s")
print("=" * 70)
