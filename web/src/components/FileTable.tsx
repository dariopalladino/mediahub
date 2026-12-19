import { useEffect, useId, useRef, useState, type ReactNode } from "react";
import { useSearchParams } from "react-router-dom";
import { api, contentUrl, previewKind, type FileRecord } from "../api";
import { extLabel, formatBytes, formatDate } from "../format";
import {
  IconArrowDown,
  IconArrowUp,
  IconArrowUpDown,
  IconAudio,
  IconChevronLeft,
  IconChevronRight,
  IconClose,
  IconCloud,
  IconDoc,
  IconDrive,
  IconImage,
  IconLayoutGrid,
  IconList,
  IconSearch,
  IconTrash,
  IconVideo,
} from "../icons";

const PER_PAGE = 24;
type SortField = "indexed_at" | "filename" | "size_bytes";
type ViewMode = "table" | "grid";

interface Props {
  onPreview: (file: FileRecord) => void;
  /** Bump to force a refetch of the current page (e.g. after a delete). */
  version?: number;
  /** When provided, each item shows a delete action. */
  onDelete?: (file: FileRecord) => void;
  /** Compact mode for the Overview dashboard. */
  compact?: boolean;
}

export function FileTable({ onPreview, version = 0, onDelete, compact = false }: Props) {
  const [params, setParams] = useSearchParams();
  const q = params.get("q") ?? "";
  const ext = params.get("ext") ?? "";

  const [pathType, setPathType] = useState<"" | "local" | "remote">("");
  const [dupOnly, setDupOnly] = useState(false);
  const [sort, setSort] = useState<SortField>("indexed_at");
  const [order, setOrder] = useState<"asc" | "desc">("desc");
  const [page, setPage] = useState(1);
  const [view, setView] = useState<ViewMode>("table");

  const [items, setItems] = useState<FileRecord[]>([]);
  const [total, setTotal] = useState(0);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);
  const [statusMsg, setStatusMsg] = useState("");

  const captionId = useId();

  // Debounce the search term so we don't hit the API on every keystroke.
  const [debouncedQ, setDebouncedQ] = useState(q);
  useEffect(() => {
    const t = setTimeout(() => setDebouncedQ(q), 250);
    return () => clearTimeout(t);
  }, [q]);

  // Reset to page 1 whenever a filter changes.
  useEffect(() => {
    setPage(1);
  }, [debouncedQ, ext, pathType, dupOnly]);

  const reqId = useRef(0);
  useEffect(() => {
    const id = ++reqId.current;
    setLoading(true);
    setError(null);
    api
      .files({
        q: debouncedQ,
        ext,
        path_type: pathType || undefined,
        is_duplicate: dupOnly || undefined,
        sort,
        order,
        page,
        per_page: compact ? 10 : PER_PAGE,
      })
      .then((r) => {
        if (id !== reqId.current) return;
        setItems(r.items);
        setTotal(r.total);
      })
      .catch((e: unknown) => {
        if (id !== reqId.current) return;
        setError(e instanceof Error ? e.message : "Failed to load files");
      })
      .finally(() => {
        if (id === reqId.current) setLoading(false);
      });
  }, [debouncedQ, ext, pathType, dupOnly, sort, order, page, version, compact]);

  const pageSize = compact ? 10 : PER_PAGE;
  const totalPages = Math.max(1, Math.ceil(total / pageSize));
  const hasFilters = Boolean(q || ext || pathType || dupOnly);

  function setUrlParam(key: string, value: string) {
    const next = new URLSearchParams(params);
    if (value) next.set(key, value);
    else next.delete(key);
    setParams(next, { replace: true });
  }

  function clearAllFilters() {
    const next = new URLSearchParams(params);
    next.delete("q");
    next.delete("ext");
    setParams(next, { replace: true });
    setPathType("");
    setDupOnly(false);
  }

  function toggleSort(field: SortField, label: string) {
    const nextOrder = sort === field ? (order === "asc" ? "desc" : "asc") : "desc";
    setSort(field);
    setOrder(nextOrder);
    setStatusMsg(`Sorted by ${label}, ${nextOrder === "asc" ? "ascending" : "descending"}`);
  }

  return (
    <div className="card overflow-hidden">
      {/* Screen-reader sort/status announcement */}
      <div role="status" aria-live="polite" className="sr-status">
        {statusMsg}
      </div>

      {/* Filter bar */}
      <div className="flex flex-wrap items-center gap-2.5 border-b border-hairline bg-surface p-3.5">
        <div className="relative min-w-[200px] flex-1 sm:max-w-xs">
          <span className="pointer-events-none absolute left-3 top-1/2 -translate-y-1/2 text-muted">
            <IconSearch width={15} height={15} />
          </span>
          <input
            type="search"
            value={q}
            onChange={(e) => setUrlParam("q", e.target.value)}
            placeholder="Filter by filename or path…"
            aria-label="Filter files by name or path"
            className="w-full rounded-xl border border-hairline bg-page py-1.5 pl-9 pr-3 text-sm text-ink placeholder:text-muted focus:border-brand focus:bg-surface focus:outline-none focus:ring-2 focus:ring-brand/15"
          />
        </div>

        {/* Segmented location filter */}
        <div
          role="group"
          aria-label="Filter by storage location"
          className="inline-flex rounded-xl border border-hairline bg-page p-0.5 text-xs font-medium"
        >
          {(
            [
              ["", "All"],
              ["local", "Local"],
              ["remote", "SMB"],
            ] as const
          ).map(([val, label]) => (
            <button
              key={label}
              type="button"
              onClick={() => setPathType(val)}
              aria-pressed={pathType === val}
              className={`rounded-lg px-2.5 py-1 transition-colors ${
                pathType === val
                  ? "bg-brand text-white shadow-sm"
                  : "text-ink-2 hover:text-ink"
              }`}
            >
              {label}
            </button>
          ))}
        </div>

        {/* Duplicates toggle */}
        <button
          type="button"
          onClick={() => setDupOnly((v) => !v)}
          aria-pressed={dupOnly}
          className={`inline-flex items-center gap-1.5 rounded-xl border px-3 py-1.5 text-xs font-semibold transition-colors ${
            dupOnly
              ? "border-brand bg-surface-tint text-brand"
              : "border-hairline bg-page text-ink-2 hover:bg-surface-2 hover:text-ink"
          }`}
        >
          <span
            className={`h-2 w-2 rounded-full ${dupOnly ? "bg-brand" : "bg-muted/50"}`}
            aria-hidden="true"
          />
          Duplicates only
        </button>

        {hasFilters && (
          <button
            type="button"
            onClick={clearAllFilters}
            className="inline-flex items-center gap-1 rounded-xl px-2.5 py-1.5 text-xs font-semibold text-brand hover:bg-surface-tint"
          >
            <IconClose width={14} height={14} /> Clear
          </button>
        )}

        <div className="ml-auto flex items-center gap-2.5">
          <span className="text-xs font-medium tabular-nums text-muted">
            {loading ? "Loading…" : `${total.toLocaleString()} ${total === 1 ? "file" : "files"}`}
          </span>

          {!compact && (
            <div
              role="group"
              aria-label="View layout"
              className="inline-flex rounded-xl border border-hairline bg-page p-0.5"
            >
              <button
                type="button"
                onClick={() => setView("table")}
                aria-pressed={view === "table"}
                aria-label="Table view"
                title="Table view"
                className={`rounded-lg p-1.5 transition-colors ${
                  view === "table" ? "bg-surface text-brand shadow-sm" : "text-muted hover:text-ink"
                }`}
              >
                <IconList width={16} height={16} />
              </button>
              <button
                type="button"
                onClick={() => setView("grid")}
                aria-pressed={view === "grid"}
                aria-label="Grid view"
                title="Grid view"
                className={`rounded-lg p-1.5 transition-colors ${
                  view === "grid" ? "bg-surface text-brand shadow-sm" : "text-muted hover:text-ink"
                }`}
              >
                <IconLayoutGrid width={16} height={16} />
              </button>
            </div>
          )}
        </div>
      </div>

      {/* Content */}
      {loading && items.length === 0 ? (
        <div className="p-6">
          <div className="space-y-2.5">
            {Array.from({ length: compact ? 5 : 8 }).map((_, i) => (
              <div key={i} className="h-11 animate-pulse rounded-xl bg-surface-2/70" />
            ))}
          </div>
        </div>
      ) : error ? (
        <div className="px-4 py-12 text-center text-sm font-medium text-brand">{error}</div>
      ) : items.length === 0 ? (
        <div className="px-4 py-14 text-center">
          <p className="text-sm font-medium text-ink">No files match the current filters.</p>
          {hasFilters && (
            <button type="button" onClick={clearAllFilters} className="btn-secondary mt-3">
              Reset filters
            </button>
          )}
        </div>
      ) : view === "grid" && !compact ? (
        <div className="grid grid-cols-1 gap-3 p-4 sm:grid-cols-2 md:grid-cols-3 xl:grid-cols-4">
          {items.map((f) => (
            <FileGridCard key={f.id} file={f} onPreview={onPreview} onDelete={onDelete} />
          ))}
        </div>
      ) : (
        <div
          tabIndex={0}
          role="region"
          aria-labelledby={captionId}
          className="table-region overflow-x-auto"
        >
          <table className="w-full min-w-[680px] border-collapse text-sm">
            <caption id={captionId} className="sr-status">
              Indexed media files
            </caption>
            <thead>
              <tr className="border-b border-hairline bg-page/80 text-left text-xs font-semibold uppercase tracking-wider text-muted">
                <SortableTh
                  label="Name"
                  field="filename"
                  activeField={sort}
                  order={order}
                  onSort={() => toggleSort("filename", "Name")}
                  className="w-[36%]"
                />
                <th scope="col" className="px-3.5 py-3 font-semibold">
                  Location
                </th>
                <SortableTh
                  label="Size"
                  field="size_bytes"
                  activeField={sort}
                  order={order}
                  onSort={() => toggleSort("size_bytes", "Size")}
                  align="right"
                />
                <th scope="col" className="px-3.5 py-3 font-semibold">
                  Type
                </th>
                <SortableTh
                  label="Indexed"
                  field="indexed_at"
                  activeField={sort}
                  order={order}
                  onSort={() => toggleSort("indexed_at", "Indexed")}
                  align="right"
                />
                <th scope="col" className="px-3.5 py-3 text-right font-semibold">
                  Dups
                </th>
                {onDelete && (
                  <th scope="col" className="w-12 px-2.5 py-3 text-right font-semibold">
                    <span className="sr-status">Actions</span>
                  </th>
                )}
              </tr>
            </thead>
            <tbody className="divide-y divide-hairline/70">
              {items.map((f) => (
                <tr
                  key={f.id}
                  onClick={() => onPreview(f)}
                  className="group cursor-pointer transition-colors hover:bg-surface-tint/50"
                >
                  <td className="max-w-0 px-3.5 py-3">
                    <div className="flex items-center gap-2.5">
                      <FileKindBadge extension={f.extension} />
                      <div className="min-w-0 flex-1">
                        <div className="flex items-center gap-2">
                          <span
                            className="truncate font-semibold text-ink group-hover:text-brand"
                            title={f.path}
                          >
                            {f.filename}
                          </span>
                          {f.is_duplicate && (
                            <span className="shrink-0 rounded-md bg-brand px-1.5 py-0.5 text-[10px] font-bold uppercase tracking-wide text-white">
                              dup
                            </span>
                          )}
                        </div>
                        <p className="truncate font-mono text-[11px] text-muted" title={f.path}>
                          {f.path}
                        </p>
                      </div>
                    </div>
                  </td>
                  <td className="px-3.5 py-3">
                    <span className="inline-flex items-center gap-1.5 text-xs font-medium text-ink-2">
                      {f.path_type === "remote" ? (
                        <IconCloud width={15} height={15} className="text-brand" />
                      ) : (
                        <IconDrive width={15} height={15} className="text-muted" />
                      )}
                      {f.path_type === "remote" ? "SMB" : "Local"}
                    </span>
                  </td>
                  <td className="px-3.5 py-3 text-right font-medium tabular-nums text-ink-2">
                    {formatBytes(f.size_bytes)}
                  </td>
                  <td className="px-3.5 py-3">
                    <span className="rounded-md border border-hairline bg-page px-2 py-0.5 font-mono text-xs font-medium text-ink-2">
                      {extLabel(f.extension)}
                    </span>
                  </td>
                  <td className="px-3.5 py-3 text-right text-xs tabular-nums text-muted">
                    {formatDate(f.indexed_at)}
                  </td>
                  <td className="px-3.5 py-3 text-right tabular-nums">
                    {(f.duplicate_count ?? 0) > 0 ? (
                      <span
                        className="inline-flex min-w-[24px] items-center justify-center rounded-full bg-surface-tint px-2 py-0.5 text-xs font-bold text-brand"
                        title={`${f.duplicate_count} other file(s) share this content`}
                      >
                        {f.duplicate_count}
                      </span>
                    ) : (
                      <span className="text-xs text-muted">0</span>
                    )}
                  </td>
                  {onDelete && (
                    <td className="px-2.5 py-3 text-right">
                      <button
                        type="button"
                        onClick={(e) => {
                          e.stopPropagation();
                          onDelete(f);
                        }}
                        className="rounded-lg p-1.5 text-muted transition-colors hover:bg-surface-tint hover:text-brand"
                        aria-label={`Delete ${f.filename}`}
                        title="Delete file"
                      >
                        <IconTrash width={16} height={16} />
                      </button>
                    </td>
                  )}
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}

      {/* Pagination */}
      {!compact && (
        <div className="flex items-center justify-between gap-3 border-t border-hairline bg-surface px-4 py-3">
          <span className="text-xs font-medium text-muted tabular-nums">
            Page <strong className="text-ink">{page}</strong> of{" "}
            <strong className="text-ink">{totalPages}</strong>
          </span>
          <div className="flex items-center gap-1.5">
            <PageBtn
              disabled={page <= 1}
              onClick={() => setPage((p) => Math.max(1, p - 1))}
              label="Previous page"
            >
              <IconChevronLeft width={16} height={16} />
              <span className="hidden sm:inline">Previous</span>
            </PageBtn>
            <PageBtn
              disabled={page >= totalPages}
              onClick={() => setPage((p) => Math.min(totalPages, p + 1))}
              label="Next page"
            >
              <span className="hidden sm:inline">Next</span>
              <IconChevronRight width={16} height={16} />
            </PageBtn>
          </div>
        </div>
      )}
    </div>
  );
}

function FileKindBadge({ extension }: { extension: string | null }) {
  const kind = previewKind(extension);
  const cls = "flex h-8 w-8 shrink-0 items-center justify-center rounded-lg border";
  switch (kind) {
    case "image":
      return (
        <span className={`${cls} border-brand/20 bg-surface-tint text-brand`}>
          <IconImage width={16} height={16} />
        </span>
      );
    case "video":
      return (
        <span className={`${cls} border-brand/20 bg-surface-tint text-brand`}>
          <IconVideo width={16} height={16} />
        </span>
      );
    case "audio":
      return (
        <span className={`${cls} border-hairline bg-page text-ink-2`}>
          <IconAudio width={16} height={16} />
        </span>
      );
    default:
      return (
        <span className={`${cls} border-hairline bg-page text-muted`}>
          <IconDoc width={16} height={16} />
        </span>
      );
  }
}

function FileGridCard({
  file,
  onPreview,
  onDelete,
}: {
  file: FileRecord;
  onPreview: (f: FileRecord) => void;
  onDelete?: (f: FileRecord) => void;
}) {
  const kind = previewKind(file.extension);
  const [imgError, setImgError] = useState(false);

  return (
    <div
      onClick={() => onPreview(file)}
      onKeyDown={(e) => {
        if (e.key === "Enter" || e.key === " ") {
          e.preventDefault();
          onPreview(file);
        }
      }}
      role="button"
      tabIndex={0}
      className="group relative flex cursor-pointer flex-col overflow-hidden rounded-2xl border border-hairline bg-surface transition-all hover:border-brand/40 hover:shadow-elevated"
    >
      <div className="relative flex h-36 items-center justify-center overflow-hidden bg-page">
        {kind === "image" && !imgError ? (
          <img
            src={contentUrl(file.id)}
            alt={file.filename}
            loading="lazy"
            onError={() => setImgError(true)}
            className="h-full w-full object-cover transition-transform duration-300 group-hover:scale-105"
          />
        ) : (
          <FileKindBadge extension={file.extension} />
        )}

        {file.is_duplicate && (
          <span className="absolute left-2.5 top-2.5 rounded-md bg-brand px-1.5 py-0.5 text-[10px] font-bold uppercase text-white shadow-sm">
            dup
          </span>
        )}

        <span className="absolute right-2.5 top-2.5 rounded-md border border-hairline bg-surface/90 px-1.5 py-0.5 font-mono text-[10px] font-semibold text-ink-2 backdrop-blur-sm">
          {extLabel(file.extension)}
        </span>
      </div>

      <div className="flex flex-1 flex-col p-3">
        <div className="flex items-start justify-between gap-2">
          <div className="min-w-0 flex-1">
            <h3 className="truncate text-sm font-semibold text-ink group-hover:text-brand" title={file.filename}>
              {file.filename}
            </h3>
            <p className="mt-0.5 truncate font-mono text-[11px] text-muted" title={file.path}>
              {file.path}
            </p>
          </div>
          {onDelete && (
            <button
              type="button"
              onClick={(e) => {
                e.stopPropagation();
                onDelete(file);
              }}
              aria-label={`Delete ${file.filename}`}
              className="shrink-0 rounded-lg p-1 text-muted hover:bg-surface-tint hover:text-brand"
            >
              <IconTrash width={15} height={15} />
            </button>
          )}
        </div>

        <div className="mt-auto flex items-center justify-between pt-3 text-xs text-muted">
          <span className="tabular-nums font-medium text-ink-2">{formatBytes(file.size_bytes)}</span>
          <span className="inline-flex items-center gap-1">
            {file.path_type === "remote" ? <IconCloud width={13} height={13} /> : <IconDrive width={13} height={13} />}
            {file.path_type === "remote" ? "SMB" : "Local"}
          </span>
        </div>
      </div>
    </div>
  );
}

function SortableTh({
  label,
  field,
  activeField,
  order,
  onSort,
  align = "left",
  className = "",
}: {
  label: string;
  field: SortField;
  activeField: SortField;
  order: "asc" | "desc";
  onSort: () => void;
  align?: "left" | "right";
  className?: string;
}) {
  const isSorted = activeField === field;
  const ariaSort = isSorted ? (order === "asc" ? "ascending" : "descending") : undefined;

  return (
    <th scope="col" aria-sort={ariaSort} className={`p-0 font-semibold ${className}`}>
      <button
        type="button"
        onClick={onSort}
        aria-description="Sortable"
        className={`flex w-full items-center gap-1.5 px-3.5 py-3 text-xs font-semibold uppercase tracking-wider transition-colors hover:text-ink ${
          align === "right" ? "justify-end" : "justify-start"
        } ${isSorted ? "text-brand" : "text-muted"}`}
      >
        <span>{label}</span>
        <span aria-hidden="true">
          {!isSorted ? (
            <IconArrowUpDown width={13} height={13} className="opacity-50" />
          ) : order === "asc" ? (
            <IconArrowUp width={13} height={13} />
          ) : (
            <IconArrowDown width={13} height={13} />
          )}
        </span>
      </button>
    </th>
  );
}

function PageBtn({
  children,
  disabled,
  onClick,
  label,
}: {
  children: ReactNode;
  disabled?: boolean;
  onClick: () => void;
  label: string;
}) {
  return (
    <button
      type="button"
      onClick={onClick}
      disabled={disabled}
      aria-label={label}
      className="inline-flex items-center gap-1 rounded-xl border border-hairline bg-surface px-3 py-1.5 text-xs font-semibold text-ink-2 transition-colors hover:bg-surface-2 hover:text-ink disabled:cursor-not-allowed disabled:opacity-40"
    >
      {children}
    </button>
  );
}
