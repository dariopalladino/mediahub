// Typed client for the MediaHub API (mediactl/webapp.py). All calls go through
// the Vite dev proxy at /api (see vite.config.ts), so no absolute origin here.

export interface Stats {
  total_files: number;
  total_size_bytes: number;
  duplicate_files: number;
  duplicate_size_bytes: number;
  by_extension: Record<string, number>;
}

export interface FileRecord {
  id: number;
  path: string;
  smb_uri: string | null;
  path_type: "local" | "remote";
  filename: string;
  extension: string | null;
  size_bytes: number | null;
  mime_type: string | null;
  created_at: string | null;
  modified_at: string | null;
  md5: string | null;
  sha256: string | null;
  is_duplicate: boolean;
  scan_status: string | null;
  indexed_at: string | null;
  metadata: Record<string, unknown>;
  tags?: string[];
  canonical_path?: string | null;
  /** How many *other* indexed files share this file's content hash (0 = unique). */
  duplicate_count?: number;
}

export interface FilesPage {
  total: number;
  page: number;
  per_page: number;
  items: FileRecord[];
}

export interface ActivityItem {
  id: number;
  started_at: string | null;
  completed_at: string | null;
  files_scanned: number | null;
  files_updated: number | null;
  errors_count: number | null;
}

export interface Health {
  status: string;
  db_path: string;
}

/** A background scan/dedupe job (see mediactl/jobs.py). */
export interface Job {
  id: string;
  kind: "scan" | "dedupe";
  status: "pending" | "running" | "completed" | "failed";
  created_at: string;
  started_at: string | null;
  completed_at: string | null;
  stage: string;
  files_processed: number;
  current: string | null;
  result: Record<string, unknown> | null;
  error: string | null;
}

export interface JobStart {
  id: string;
  kind: string;
  status: string;
}

// --- Semantic knowledge base (read-only) + semantic-job scheduling ----------

/** A content-level knowledge record as listed by GET /api/knowledge. */
export interface KnowledgeRecord {
  knowledge_id: string;
  title: string | null;
  summary: string | null;
  topics: string[];
  status: "active" | "stale";
  processed_at: string;
}

/** Full detail for one record (GET /api/knowledge/{id}). */
export interface KnowledgeDetail extends KnowledgeRecord {
  description: string | null;
  entities: { name: string | null; type: string | null }[];
  dates: string[];
  locations: string[];
  model_name: string | null;
  files: { id: number; path: string; extension: string | null }[];
}

/** A record related via a Relationship edge (GET /api/knowledge/{id}/related). */
export interface KnowledgeRelated {
  knowledge_id: string;
  title: string | null;
  type: string;
  confidence: number;
  files: { id: number; path: string; extension: string | null }[];
}

/** Aggregate counts across the knowledge base (GET /api/knowledge/stats). */
export interface KnowledgeStats {
  records: number;
  active_records: number;
  stale_records: number;
  entities: number;
  relationships: number;
  topics: number;
}

/** A named, repeatable semantic processing job (GET /api/semantic-jobs). */
export interface SemanticJob {
  id: number;
  name: string;
  trigger: "manual" | "cron";
  cron_expr: string | null;
  provider: string;
  model_name: string;
  batch_size: number;
  status: "active" | "paused";
  created_at: string;
  /** Status of the job's most recent run, or null when it has never run. */
  latest_run_status: string | null;
}

/** One execution of a semantic job (GET /api/semantic-jobs/{id}/runs). */
export interface SemanticJobRun {
  id: number;
  status: "pending" | "running" | "completed" | "failed" | "cancelled" | "interrupted";
  started_at: string | null;
  completed_at: string | null;
  files_total: number;
  files_done: number;
  error: string | null;
}

export type PreviewKind = "image" | "video" | "audio" | "pdf" | "download";

export interface FilesQuery {
  q?: string;
  ext?: string;
  path_type?: "local" | "remote";
  is_duplicate?: boolean;
  sort?: string;
  order?: "asc" | "desc";
  page?: number;
  per_page?: number;
}

async function getJson<T>(url: string): Promise<T> {
  const res = await fetch(url, { headers: { Accept: "application/json" } });
  if (!res.ok) {
    let detail = res.statusText;
    try {
      const body = (await res.json()) as { detail?: unknown };
      if (typeof body.detail === "string") detail = body.detail;
    } catch {
      /* non-JSON error body */
    }
    throw new Error(`${res.status}: ${detail}`);
  }
  return (await res.json()) as T;
}

function buildFilesUrl(params: FilesQuery): string {
  const sp = new URLSearchParams();
  if (params.q) sp.set("q", params.q);
  if (params.ext) sp.set("ext", params.ext);
  if (params.path_type) sp.set("path_type", params.path_type);
  if (params.is_duplicate !== undefined) sp.set("is_duplicate", String(params.is_duplicate));
  if (params.sort) sp.set("sort", params.sort);
  if (params.order) sp.set("order", params.order);
  if (params.page) sp.set("page", String(params.page));
  if (params.per_page) sp.set("per_page", String(params.per_page));
  const qs = sp.toString();
  return `/api/files${qs ? `?${qs}` : ""}`;
}

// The bearer token for the mutating (scan/dedupe) endpoints. Kept in localStorage
// as a per-viewer convenience: it is the operator's own credential for this
// browser, never shared state. The backend gate is fail-closed — without a token
// configured server-side, jobs are disabled (503) regardless of this value.
const TOKEN_KEY = "mediahub.apiToken";

export function getJobToken(): string {
  try {
    return localStorage.getItem(TOKEN_KEY) ?? "";
  } catch {
    return ""; // storage blocked (private mode) — treat as no token
  }
}

export function setJobToken(token: string): void {
  try {
    if (token) localStorage.setItem(TOKEN_KEY, token);
    else localStorage.removeItem(TOKEN_KEY);
  } catch {
    /* storage blocked — token just won't persist */
  }
}

// Shared: pull a human-readable `detail` out of an error body, falling back to
// the status text. Used by every mutating call below.
async function errorDetail(res: Response): Promise<string> {
  let detail = res.statusText;
  try {
    const b = (await res.json()) as { detail?: unknown };
    if (typeof b.detail === "string") detail = b.detail;
  } catch {
    /* non-JSON error body */
  }
  return `${res.status}: ${detail}`;
}

function authHeaders(): Record<string, string> {
  const token = getJobToken();
  return { Accept: "application/json", ...(token ? { Authorization: `Bearer ${token}` } : {}) };
}

// Token-protected GET (the delete preview). Same auth gate as the mutating calls.
async function getJsonAuth<T>(url: string): Promise<T> {
  const res = await fetch(url, { headers: authHeaders() });
  if (!res.ok) throw new Error(await errorDetail(res));
  return (await res.json()) as T;
}

/** What a destructive delete of `id` would do (read-only, token-protected). */
export interface DeletePreview {
  /** True when this file is a duplicate group's canonical and deleting it promotes another copy. */
  is_canonical: boolean;
  /** The file that would become the new canonical, when `is_canonical`; else null. */
  promoted: { id: number; path: string; filename: string } | null;
  /** How many other copies of this content would remain after the delete. */
  remaining: number;
}

async function postJob<T>(url: string, body: unknown): Promise<T> {
  const res = await fetch(url, {
    method: "POST",
    headers: { ...authHeaders(), "Content-Type": "application/json" },
    body: JSON.stringify(body),
  });
  if (!res.ok) throw new Error(await errorDetail(res));
  return (await res.json()) as T;
}

// Token-protected DELETE. Destructive: removes the file from disk/NAS and the index.
async function deleteJob<T>(url: string): Promise<T> {
  const res = await fetch(url, { method: "DELETE", headers: authHeaders() });
  if (!res.ok) throw new Error(await errorDetail(res));
  return (await res.json()) as T;
}

export const api = {
  health: () => getJson<Health>("/api/health"),
  stats: () => getJson<Stats>("/api/stats"),
  files: (params: FilesQuery = {}) => getJson<FilesPage>(buildFilesUrl(params)),
  file: (id: number) => getJson<FileRecord>(`/api/file/${id}`),
  /** The other indexed files sharing this file's content hash (full records). */
  duplicates: (id: number) => getJson<{ items: FileRecord[] }>(`/api/file/${id}/duplicates`),
  activity: (limit = 20) => getJson<{ items: ActivityItem[] }>(`/api/activity?limit=${limit}`),
  // Mutating endpoints (token-protected). Polling reads need no token.
  startJob: (kind: "scan" | "dedupe", opts?: { target?: string; dry_run?: boolean }) =>
    postJob<JobStart>("/api/jobs", { kind, target: opts?.target ?? null, dry_run: opts?.dry_run ?? false }),
  job: (id: string) => getJson<Job>(`/api/jobs/${id}`),
  jobs: (limit = 20) => getJson<{ items: Job[] }>(`/api/jobs?limit=${limit}`),
  /** What a destructive delete of `id` would do (read-only, token-protected). */
  deletePreview: (id: number) => getJsonAuth<DeletePreview>(`/api/file/${id}/delete-preview`),
  /** Destructively delete one file — from its original location AND the index. */
  deleteFile: (id: number) => deleteJob<{ deleted: boolean; id: number }>(`/api/file/${id}`),
  // Semantic knowledge base (read-only).
  knowledge: (limit = 50, offset = 0) => getJson<{ items: KnowledgeRecord[] }>(`/api/knowledge?limit=${limit}&offset=${offset}`),
  knowledgeStats: () => getJson<KnowledgeStats>("/api/knowledge/stats"),
  knowledgeRecord: (id: string) => getJson<KnowledgeDetail>(`/api/knowledge/${encodeURIComponent(id)}`),
  knowledgeRelated: (id: string) => getJson<{ items: KnowledgeRelated[] }>(`/api/knowledge/${encodeURIComponent(id)}/related`),
  semanticJobs: () => getJson<{ items: SemanticJob[] }>("/api/semantic-jobs"),
  semanticJobRuns: (jobId: number) => getJson<{ items: SemanticJobRun[] }>(`/api/semantic-jobs/${jobId}/runs`),
  // Semantic-job scheduling (token-protected).
  createSemanticJob: (body: { name: string; filters?: Record<string, unknown> | null; trigger?: "manual" | "cron"; cron_expr?: string | null }) =>
    postJob<{ id: number; name: string; status: string }>("/api/semantic-jobs", body),
  runSemanticJob: (jobId: number) => postRun<{ run_id: number; status: string }>(`/api/semantic-jobs/${jobId}/run`),
};

/** Token-protected POST with no body (start a semantic run). */
async function postRun<T>(url: string): Promise<T> {
  const res = await fetch(url, { method: "POST", headers: authHeaders() });
  if (!res.ok) throw new Error(await errorDetail(res));
  return (await res.json()) as T;
}

/** URL that streams a file's bytes (Range-capable) for <img>/<video>/<audio>/pdf. */
export function contentUrl(id: number): string {
  return `/api/content/${id}`;
}

/** Mirror of the backend's preview_kind() so the UI can pick a renderer. */
export function previewKind(extension: string | null): PreviewKind {
  const ext = (extension ?? "").toLowerCase().replace(/^\./, "");
  if (["jpg", "jpeg", "png", "gif", "webp", "bmp", "svg"].includes(ext)) return "image";
  if (["mp4", "m4v", "webm", "mov"].includes(ext)) return "video";
  if (["mp3", "wav", "ogg", "oga", "opus", "m4a", "aac"].includes(ext)) return "audio";
  if (ext === "pdf") return "pdf";
  return "download";
}
