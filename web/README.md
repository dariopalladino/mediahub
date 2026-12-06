# MediaHub dashboard (web)

React + TypeScript + Tailwind CSS frontend for the `mediactl` index. It talks to
the FastAPI backend in `../mediactl/webapp.py` (started with `mediactl serve`).

## Run in development

Two terminals:

```bash
# 1. API (from the repo root, app/) — serves /api on :8000
mediactl serve --config config.yaml

# 2. Frontend (from web/) — Vite dev server on :5173, proxies /api → :8000
cd web
npm install
npm run dev
```

Open http://localhost:5173. The Vite proxy forwards `/api/*` to the backend
(override the target with `MEDIAHUB_API=http://host:port`).

## Build for production

```bash
npm run build     # type-checks (tsc -b) then bundles to dist/
```

Serve `dist/` from any static host and reverse-proxy `/api` to the backend.
The app uses hash-based routing, so no server rewrites are needed.

## What it shows

- **Overview** — KPI tiles (files, size, duplicates, scan runs), files-by-extension
  bars, storage split meter, scan-activity trend, a recent-files table, and the activity feed.
- **Files** — full searchable/filterable/sortable/paginated table; click a row to preview.
- **Activity** — scan history and per-run trend.

### Previews (by extension)

| Kind | How it opens |
|------|--------------|
| image (jpg/png/webp/…) | inline `<img>` |
| video (mp4/mov/webm) | HTML5 player, seekable via HTTP Range |
| audio (mp3/m4a/ogg/…) | HTML5 player |
| pdf | in-browser `<iframe>` |
| anything else | download / open with your default app |

Content is streamed from `GET /api/content/{id}`. Remote (SMB) files are only
streamed when the file's host matches the configured NAS — otherwise the API
refuses (403) and the UI offers a download fallback.
