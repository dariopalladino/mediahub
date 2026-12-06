import { useEffect, useRef, useState } from "react";
import type { ReactNode } from "react";
import { useSearchParams } from "react-router-dom";
import { api, type FileRecord } from "../api";
import { formatBytes, formatDate, extLabel } from "../format";
import { IconChevronLeft, IconChevronRight, IconCloud, IconDrive, IconSearch, IconTrash } from "../icons";

const PER_PAGE = 25;
type SortField = "indexed_at" | "filename" | "size_bytes";

interface Props {
  onPreview: (file: FileRecord) => void;
  /** Bump to force a refetch of the current page (e.g. after a delete). */
  version?: number;
  /** When provided, each row shows a delete button that calls this. */
  onDelete?: (file: FileRecord) => void;
}

export function FileTable({ onPreview, version = 0, onDelete }: Props) {
  const [params, setParams] = useSearchParams();
  // q and ext live in the URL so the header search + extension chips can drive them.
  const q = params.get("q") ?? "";
  const ext = params.get("ext") ?? "";

  const [pathType, setPathType] = useState<"" | "local" | "remote">("");
  const [dupOnly, setDupOnly] = useState(false);
  const [sort, setSort] = useState<SortField>("indexed_at");
  const [order, setOrder] = useState<"asc" | "desc">("desc");
  const [page, setPage] = useState(1);

  const [items, setItems] = useState<FileRecord[]>([]);
  const [total, setTotal] = useState(0);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);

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
      .files({ q: debouncedQ, ext, path_type: pathType || undefined, is_duplicate: dupOnly || undefined, sort, order, page, per_page: PER_PAGE })
      .then((r) => {
        if (id !== reqId.current) return; // stale response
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
  }, [debouncedQ, ext, pathType, dupOnly, sort, order, page, version]);

  const totalPages = Math.max(1, Math.ceil(total / PER_PAGE));

  function setUrlParam(key: string, value: string) {
    const next = new URLSearchParams(params);
    if (value) next.set(key, value);
    else next.delete(key);
    setParams(next, { replace: true });
  }

  function toggleSort(field: SortField) {
    if (sort === field) setOrder((o) => (o === "asc" ? "desc" : "asc"));
    else {
      setSort(field);
      setOrder("desc");
    }
  }

  const sortIndicator = (field: SortField) => (sort === field ? (order === "asc" ? " ↑" : " ↓") : "");

  return (
    <div className="rounded-xl border border-hairline bg-surface">
      {/* Filter bar */}
      <div className="flex flex-wrap items-center gap-2 border-b border-hairline p-3">
        <div className="relative min-w-[180px] flex-1 sm:max-w-xs">
          <span className="pointer-events-none absolute left-2.5 top-1/2 -translate-y-1/2 text-muted">
            <IconSearch width={16} height={16} />
          </span>
          <input
            value={q}
            onChange={(e) => setUrlParam("q", e.target.value)}
            placeholder="Filter by name or path…"
            className="w-full rounded-lg border border-hairline bg-surface-2/60 py-1.5 pl-8 pr-3 text-sm text-ink placeholder:text-muted focus:border-s1/50 focus:outline-none focus:ring-2 focus:ring-s1/20"
          />
        </div>

        <select
          value={pathType}
          onChange={(e) => setPathType(e.target.value as "" | "local" | "remote")}
          className="rounded-lg border border-hairline bg-surface-2/60 px-2.5 py-1.5 text-sm text-ink focus:outline-none"
        >
          <option value="">All locations</option>
          <option value="remote">Remote (SMB)</option>
          <option value="local">Local</option>
        </select>

        <label className="flex cursor-pointer items-center gap-2 rounded-lg border border-hairline bg-surface-2/60 px-2.5 py-1.5 text-sm text-ink">
          <input type="checkbox" checked={dupOnly} onChange={(e) => setDupOnly(e.target.checked)} className="accent-[rgb(var(--s8))]" />
          Duplicates only
        </label>

        <span className="ml-auto text-xs tabular-nums text-muted">
          {loading ? "…" : `${total.toLocaleString()} files`}
        </span>
      </div>

      {/* Table */}
      <div className="overflow-x-auto">
        <table className="w-full min-w-[720px] border-collapse text-sm">
          <thead>
            <tr className="border-b border-hairline text-left text-xs uppercase tracking-wide text-muted">
              <Th onClick={() => toggleSort("filename")} className="w-[34%]">
                Name{sortIndicator("filename")}
              </Th>
              <th className="px-3 py-2.5 font-medium">Location</th>
              <Th onClick={() => toggleSort("size_bytes")} className="text-right">
                Size{sortIndicator("size_bytes")}
              </Th>
              <th className="px-3 py-2.5 font-medium">Type</th>
              <Th onClick={() => toggleSort("indexed_at")} className="text-right">
                Indexed{sortIndicator("indexed_at")}
              </Th>
              <th className="px-3 py-2.5 text-right font-medium">Dups</th>
              {onDelete && <th className="w-10 px-2 py-2.5" aria-label="Actions" />}
            </tr>
          </thead>
          <tbody>
            {loading && items.length === 0 ? (
              <tr>
                <td colSpan={6 + (onDelete ? 1 : 0)} className="px-3 py-12 text-center text-muted">
                  Loading files…
                </td>
              </tr>
            ) : error ? (
              <tr>
                <td colSpan={6 + (onDelete ? 1 : 0)} className="px-3 py-12 text-center text-s8">
                  {error}
                </td>
              </tr>
            ) : items.length === 0 ? (
              <tr>
                <td colSpan={6 + (onDelete ? 1 : 0)} className="px-3 py-12 text-center text-muted">
                  No files match the current filters.
                </td>
              </tr>
            ) : (
              items.map((f) => (
                <tr
                  key={f.id}
                  onClick={() => onPreview(f)}
                  className="cursor-pointer border-b border-hairline/70 last:border-0 hover:bg-surface-2/50"
                >
                  <td className="max-w-0 px-3 py-2.5">
                    <div className="flex items-center gap-2">
                      {f.is_duplicate && (
                        <span className="shrink-0 rounded bg-s8/12 px-1.5 py-0.5 text-[10px] font-semibold uppercase text-s8">
                          dup
                        </span>
                      )}
                      <span className="truncate font-medium text-ink" title={f.path}>
                        {f.filename}
                      </span>
                    </div>
                  </td>
                  <td className="px-3 py-2.5">
                    <span className="inline-flex items-center gap-1.5 text-ink-2">
                      {f.path_type === "remote" ? <IconCloud width={16} height={16} /> : <IconDrive width={16} height={16} />}
                      {f.path_type === "remote" ? "SMB" : "Local"}
                    </span>
                  </td>
                  <td className="px-3 py-2.5 text-right tabular-nums text-ink-2">{formatBytes(f.size_bytes)}</td>
                  <td className="px-3 py-2.5">
                    <span className="rounded bg-surface-2 px-1.5 py-0.5 font-mono text-xs text-ink-2">
                      {extLabel(f.extension)}
                    </span>
                  </td>
                  <td className="px-3 py-2.5 text-right tabular-nums text-muted">{formatDate(f.indexed_at)}</td>
                  <td className="px-3 py-2.5 text-right tabular-nums">
                    {(f.duplicate_count ?? 0) > 0 ? (
                      <span className="rounded bg-s8/12 px-1.5 py-0.5 text-xs font-semibold text-s8" title={`${f.duplicate_count} duplicate file(s) share this content`}>
                        {f.duplicate_count}
                      </span>
                    ) : (
                      <span className="text-muted">0</span>
                    )}
                  </td>
                  {onDelete && (
                    <td className="px-2 py-2.5 text-right">
                      <button
                        onClick={(e) => {
                          e.stopPropagation(); // don't open the preview
                          onDelete(f);
                        }}
                        className="rounded-lg p-1.5 text-muted transition-colors hover:bg-s8/12 hover:text-s8"
                        aria-label={`Delete ${f.filename}`}
                        title="Delete file (removes it from disk/NAS and the index)"
                      >
                        <IconTrash width={16} height={16} />
                      </button>
                    </td>
                  )}
                </tr>
              ))
            )}
          </tbody>
        </table>
      </div>

      {/* Pagination */}
      <div className="flex items-center justify-between gap-3 border-t border-hairline p-3">
        <span className="text-xs text-muted">
          Page {page} of {totalPages}
        </span>
        <div className="flex items-center gap-1">
          <PageBtn disabled={page <= 1} onClick={() => setPage((p) => Math.max(1, p - 1))} label="Previous">
            <IconChevronLeft width={18} height={18} />
          </PageBtn>
          <PageBtn disabled={page >= totalPages} onClick={() => setPage((p) => Math.min(totalPages, p + 1))} label="Next">
            <IconChevronRight width={18} height={18} />
          </PageBtn>
        </div>
      </div>
    </div>
  );
}

function Th({ children, onClick, className = "" }: { children: ReactNode; onClick?: () => void; className?: string }) {
  return (
    <th
      onClick={onClick}
      className={`px-3 py-2.5 font-medium ${onClick ? "cursor-pointer select-none hover:text-ink" : ""} ${className}`}
    >
      {children}
    </th>
  );
}

function PageBtn({ children, disabled, onClick, label }: { children: ReactNode; disabled?: boolean; onClick: () => void; label: string }) {
  return (
    <button
      onClick={onClick}
      disabled={disabled}
      aria-label={label}
      className="rounded-lg border border-hairline p-1.5 text-ink-2 transition-colors hover:bg-surface-2 disabled:cursor-not-allowed disabled:opacity-40"
    >
      {children}
    </button>
  );
}
