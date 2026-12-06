# syntax=docker/dockerfile:1

# ---------------------------------------------------------------------------
# Stage 1 — build the React dashboard (web/dist) with Node.
# ---------------------------------------------------------------------------
FROM node:22-alpine AS web

WORKDIR /web
COPY web/package.json web/package-lock.json ./
RUN npm ci
COPY web/ ./
RUN npm run build

# ---------------------------------------------------------------------------
# Stage 2 — the Python app (API + dashboard on one port).
# ---------------------------------------------------------------------------
FROM python:3.12-slim-bookworm

# Static uv binary — no separate installer/bootstrap needed.
COPY --from=ghcr.io/astral-sh/uv:latest /uv /usr/local/bin/uv

WORKDIR /app

ENV UV_COMPILE_BYTECODE=1 \
    UV_LINK_MODE=copy \
    UV_PYTHON_DOWNLOADS=never \
    PYTHONUNBUFFERED=1

# System libraries for SMB scanning. The scanner uses `smbprotocol` (pure Python,
# via cffi/cryptography/pyspnego) — it does NOT need the system libsmbclient. The
# Kerberos stack is kept because pyspnego uses it for the default `negotiate` /
# Kerberos auth path (NTLM-only setups could drop these). Installed before the
# Python deps so this layer is cached independently of code.
RUN apt-get update \
    && apt-get install -y --no-install-recommends \
        libkrb5-3 \
        libgssapi-krb5-2 \
    && rm -rf /var/lib/apt/lists/*

# Dependency layer first, keyed only on the lockfile, so an app-code change
# doesn't bust the (slow) dependency install cache.
COPY pyproject.toml uv.lock ./
RUN uv sync --frozen --no-install-project --no-dev

# Now the project itself.
COPY README.md ./
COPY mediactl ./mediactl
RUN uv sync --frozen --no-dev

# The SMB stack is installed AFTER the final `uv sync` (which prunes to the
# lockfile) so it survives. The code imports `smbclient` (register_session,
# open_file, makedirs); that module is shipped by the `smbprotocol` distribution
# (https://github.com/jborean93/smbprotocol), which also provides the lower-level
# `smbprotocol` API. It is not in pyproject/uv.lock because it has no wheel for
# the upper end of this project's `requires-python` range, so it can't be locked.
# The image is pinned to Python 3.12, where it resolves fine.
RUN uv pip install --python /app/.venv/bin/python "smbprotocol>=1.13"

# The built dashboard, served by the API from / (see mediactl/webapp.py).
COPY --from=web /web/dist ./web/dist

ENV PATH="/app/.venv/bin:${PATH}" \
    MEDIAHUB_WEB_DIST=/app/web/dist

RUN useradd --create-home --uid 1000 mediahub \
    && mkdir -p /data \
    && chown -R mediahub:mediahub /app /data
USER mediahub

# mediahub.db (plus its -wal/-shm siblings) is expected to be bind-mounted
# here from the host — see docker-compose.yml. Never baked into the image.
VOLUME ["/data"]

EXPOSE 8000

# Defaults for the container entrypoint (mediactl.webapp:main). All of these
# are overridable via docker-compose.yml / .env. The index is created on first
# run if the mounted volume is empty, so no pre-seeded DB file is required.
ENV MEDIACTL_DB_PATH=/data/mediahub.db \
    MEDIAHUB_HOST=0.0.0.0 \
    MEDIAHUB_PORT=8000

# Runtime working directory is /data (the read-write volume), NOT the build-time
# /app. This lets `docker exec mediahub mediactl <cmd>` find config.yaml on the
# volume by default (the CLI resolves --config against CWD). The webapp entrypoint
# is unaffected: it uses absolute /data/... and env-var paths, never the CWD.
WORKDIR /data

ENTRYPOINT ["python", "-m", "mediactl.webapp"]
