import { useMemo, useState, type ReactNode } from "react";
import { useSearchParams } from "react-router-dom";
import { api, type FileRecord, type Stats } from "../api";
import { useAsync } from "../useAsync";
import { FileTable } from "../components/FileTable";
import { PreviewModal } from "../components/PreviewModal";
import { ConfirmDeleteModal } from "../components/ConfirmDeleteModal";

const MAX_CHIPS = 12;

export function Files() {
  const stats = useAsync<Stats>(() => api.stats(), []);
  const [params, setParams] = useSearchParams();
  const activeExt = params.get("ext") ?? "";
  const [preview, setPreview] = useState<FileRecord | null>(null);
  const [pendingDelete, setPendingDelete] = useState<FileRecord | null>(null);
  const [version, setVersion] = useState(0);

  const chips = useMemo(() => {
    if (!stats.data) return [];
    return Object.entries(stats.data.by_extension)
      .sort((a, b) => b[1] - a[1])
      .slice(0, MAX_CHIPS)
      .map(([ext, count]) => ({ ext: ext || "unknown", count }));
  }, [stats.data]);

  function setExt(ext: string) {
    const next = new URLSearchParams(params);
    if (ext && ext !== activeExt) next.set("ext", ext);
    else next.delete("ext");
    setParams(next, { replace: true });
  }

  function handleDeleted(file: FileRecord) {
    setPendingDelete(null);
    setPreview((p) => (p && p.id === file.id ? null : p));
    setVersion((v) => v + 1);
    stats.refresh();
  }

  return (
    <div className="space-y-5">
      <div>
        <h2 className="text-xl font-bold tracking-tight text-ink">File Explorer</h2>
        <p className="text-sm text-muted">
          Search, filter, preview media inline, and inspect or remove duplicates.
        </p>
      </div>

      {chips.length > 0 && (
        <div className="flex flex-wrap items-center gap-1.5" role="group" aria-label="Filter by extension">
          <Chip active={activeExt === ""} onClick={() => setExt("")}>
            All types
          </Chip>
          {chips.map(({ ext, count }) => (
            <Chip key={ext} active={activeExt === ext} onClick={() => setExt(ext)}>
              <span className="font-mono">.{ext}</span>
              <span className={activeExt === ext ? "text-white/85" : "text-muted"}>
                {count.toLocaleString()}
              </span>
            </Chip>
          ))}
        </div>
      )}

      <FileTable onPreview={setPreview} version={version} onDelete={setPendingDelete} />

      <PreviewModal
        file={preview}
        onClose={() => setPreview(null)}
        onDelete={setPendingDelete}
        onSelectFile={setPreview}
      />

      <ConfirmDeleteModal
        file={pendingDelete}
        onClose={() => setPendingDelete(null)}
        onDeleted={handleDeleted}
      />
    </div>
  );
}

function Chip({
  active,
  onClick,
  children,
}: {
  active: boolean;
  onClick: () => void;
  children: ReactNode;
}) {
  return (
    <button
      type="button"
      onClick={onClick}
      aria-pressed={active}
      className={`inline-flex items-center gap-1.5 rounded-full border px-3 py-1 text-xs font-semibold transition-colors ${
        active
          ? "border-brand bg-brand text-white shadow-sm"
          : "border-hairline bg-surface text-ink-2 hover:border-brand/30 hover:bg-surface-tint/40 hover:text-ink"
      }`}
    >
      {children}
    </button>
  );
}
